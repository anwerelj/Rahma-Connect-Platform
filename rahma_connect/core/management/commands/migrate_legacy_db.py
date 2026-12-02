import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

from django.contrib.auth.hashers import identify_hasher
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from core.models import (
    Besoin,
    Categorie,
    DemandeAide,
    Don,
    Mission,
    ProfilAssociation,
    ProfilBeneficiaire,
    ProfilDonateur,
    Reservation,
    Stock,
    Utilisateur,
)


LEGACY_COLUMNS = {
    "core_utilisateur": {
        "id", "nom", "email", "telephone", "ville", "role", "actif",
        "date_inscription", "password_hash",
    },
    "core_categorie": {"id", "nom", "description"},
    "core_don": {
        "id", "ref", "titre", "description", "quantite", "etat", "localisation",
        "distance_km", "statut", "date_publication", "date_limite", "categorie_id",
        "donateur_id",
    },
    "core_demandeaide": {
        "id", "titre", "description", "quantite", "motif", "priorite",
        "localisation", "statut", "date_creation", "categorie_id", "beneficiaire_id",
    },
    "core_besoin": {
        "id", "description", "quantite", "priorite", "localisation",
        "statut", "categorie_id",
    },
    "core_reservation": {
        "id", "quantite", "statut", "date", "association_id", "don_id",
    },
    "core_stock": {
        "id", "nom", "quantite_actuelle", "stock_min", "stock_max", "categorie_id",
    },
    "core_mission": {
        "id", "point_collecte", "point_livraison", "distance_km", "type_livreur",
        "statut", "date_creation", "don_id", "livreur_id",
    },
}


def _read_legacy_database(path):
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    try:
        result = {}
        for table, expected_columns in LEGACY_COLUMNS.items():
            columns = {
                row["name"] for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            if not expected_columns.issubset(columns):
                raise CommandError(
                    f"{path} does not have the expected legacy schema for {table}."
                )
            result[table] = [
                dict(row)
                for row in connection.execute(f'SELECT * FROM "{table}" ORDER BY id')
            ]
        return result
    except sqlite3.Error as exc:
        raise CommandError(f"Could not read the legacy database: {exc}") from exc
    finally:
        connection.close()


def _parse_datetime(value, field_name):
    parsed = value if isinstance(value, datetime) else parse_datetime(str(value))
    if parsed is None:
        raise CommandError(f"Invalid legacy timestamp in {field_name}.")
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_default_timezone())
    return parsed


def _parse_date(value, field_name):
    if value in (None, ""):
        return None
    parsed = parse_date(str(value))
    if parsed is None:
        parsed_datetime = parse_datetime(str(value))
        parsed = parsed_datetime.date() if parsed_datetime else None
    if parsed is None:
        raise CommandError(f"Invalid legacy date in {field_name}.")
    return parsed


def _choices(model, field_name):
    return {value for value, _label in model._meta.get_field(field_name).choices}


def _require_choice(model, field_name, value):
    if value not in _choices(model, field_name):
        raise CommandError(f"Unsupported legacy value in {model.__name__}.{field_name}.")
    return value


def _import_legacy_rows(data, database):
    users = data["core_utilisateur"]
    normalized_emails = [row["email"].casefold() for row in users]
    if len(normalized_emails) != len(set(normalized_emails)):
        raise CommandError("The legacy database has duplicate e-mail addresses.")

    user_roles = {role for role, _label in Utilisateur.Role.choices}
    for row in users:
        if row["role"] not in user_roles:
            raise CommandError("The legacy database has an unsupported user role.")
        try:
            identify_hasher(row["password_hash"])
        except ValueError as exc:
            raise CommandError(
                "The legacy database contains an unsupported password hash; "
                "the original database has been left untouched."
            ) from exc

    with transaction.atomic(using=database):
        imported_users = [
            Utilisateur(
                id=row["id"],
                email=row["email"],
                nom=row["nom"],
                telephone=row["telephone"] or "",
                role=row["role"],
                ville=row["ville"] or "",
                password=row["password_hash"],
                is_active=bool(row["actif"]),
                is_staff=row["role"] == Utilisateur.Role.ADMIN,
                is_superuser=row["role"] == Utilisateur.Role.ADMIN,
                date_joined=_parse_datetime(row["date_inscription"], "date_inscription"),
            )
            for row in users
        ]
        Utilisateur.objects.using(database).bulk_create(imported_users)

        association_ids = []
        donor_profile_ids = []
        beneficiary_profile_ids = []
        for row in users:
            if row["role"] == Utilisateur.Role.ASSOCIATION:
                association_ids.append(row["id"])
            elif row["role"] == Utilisateur.Role.DONATEUR:
                donor_profile_ids.append(row["id"])
            elif row["role"] == Utilisateur.Role.BENEFICIAIRE:
                beneficiary_profile_ids.append(row["id"])

        ProfilAssociation.objects.using(database).bulk_create(
            [ProfilAssociation(utilisateur_id=pk) for pk in association_ids]
        )
        ProfilDonateur.objects.using(database).bulk_create(
            [ProfilDonateur(utilisateur_id=pk) for pk in donor_profile_ids]
        )
        ProfilBeneficiaire.objects.using(database).bulk_create(
            [ProfilBeneficiaire(utilisateur_id=pk) for pk in beneficiary_profile_ids]
        )

        Categorie.objects.using(database).bulk_create([
            Categorie(
                id=row["id"],
                nom=row["nom"],
                description=row["description"] or "",
                active=True,
            )
            for row in data["core_categorie"]
        ])

        donations = []
        for row in data["core_don"]:
            published = _parse_datetime(row["date_publication"], "date_publication")
            ref = row["ref"] or f"RAHMA-DON-{published.year}-{row['id']:04d}"
            donations.append(Don(
                id=row["id"],
                ref=ref,
                titre=row["titre"],
                categorie_id=row["categorie_id"],
                description=row["description"],
                quantite=row["quantite"],
                etat=_require_choice(Don, "etat", row["etat"]),
                localisation=row["localisation"],
                distance_km=row["distance_km"],
                statut=_require_choice(Don, "statut", row["statut"]),
                donateur_id=row["donateur_id"],
                date_publication=published,
                date_limite=_parse_date(row["date_limite"], "date_limite"),
                date_modification=published,
            ))
        Don.objects.using(database).bulk_create(donations)

        DemandeAide.objects.using(database).bulk_create([
            DemandeAide(
                id=row["id"],
                titre=row["titre"],
                description=row["description"],
                quantite=row["quantite"],
                motif=row["motif"],
                priorite=_require_choice(DemandeAide, "priorite", row["priorite"]),
                localisation=row["localisation"],
                statut=_require_choice(DemandeAide, "statut", row["statut"]),
                date_creation=_parse_datetime(row["date_creation"], "date_creation"),
                categorie_id=row["categorie_id"],
                beneficiaire_id=row["beneficiaire_id"],
            )
            for row in data["core_demandeaide"]
        ])

        besoin_statuses = {
            "actif": Besoin.Statut.ACTIF,
            "satisfait": Besoin.Statut.SATISFAIT,
            "annule": Besoin.Statut.ANNULE,
            "annulé": Besoin.Statut.ANNULE,
        }
        needs = []
        for row in data["core_besoin"]:
            status = besoin_statuses.get(row["statut"].casefold(), row["statut"])
            needs.append(Besoin(
                id=row["id"],
                association_id=None,
                categorie_id=row["categorie_id"],
                description=row["description"],
                quantite=row["quantite"],
                priorite=_require_choice(Besoin, "priorite", row["priorite"]),
                localisation=row["localisation"],
                statut=_require_choice(Besoin, "statut", status),
            ))
        Besoin.objects.using(database).bulk_create(needs)

        Reservation.objects.using(database).bulk_create([
            Reservation(
                id=row["id"],
                quantite=row["quantite"],
                statut=_require_choice(Reservation, "statut", row["statut"]),
                date_creation=_parse_datetime(row["date"], "reservation.date"),
                association_id=row["association_id"],
                don_id=row["don_id"],
            )
            for row in data["core_reservation"]
        ])

        Stock.objects.using(database).bulk_create([
            Stock(
                id=row["id"],
                association_id=None,
                nom=row["nom"],
                quantite_actuelle=row["quantite_actuelle"],
                stock_min=row["stock_min"],
                stock_max=row["stock_max"],
                categorie_id=row["categorie_id"],
            )
            for row in data["core_stock"]
        ])

        Mission.objects.using(database).bulk_create([
            Mission(
                id=row["id"],
                don_id=row["don_id"],
                reservation_id=None,
                association_id=None,
                point_collecte=row["point_collecte"],
                point_livraison=row["point_livraison"],
                distance_km=row["distance_km"],
                type_livreur=row["type_livreur"] or "",
                statut=_require_choice(Mission, "statut", row["statut"]),
                livreur_id=row["livreur_id"],
                date_creation=_parse_datetime(row["date_creation"], "mission.date_creation"),
            )
            for row in data["core_mission"]
        ])

    expected_counts = {
        "core_utilisateur": Utilisateur.objects.using(database).count(),
        "core_categorie": Categorie.objects.using(database).count(),
        "core_don": Don.objects.using(database).count(),
        "core_demandeaide": DemandeAide.objects.using(database).count(),
        "core_besoin": Besoin.objects.using(database).count(),
        "core_reservation": Reservation.objects.using(database).count(),
        "core_stock": Stock.objects.using(database).count(),
        "core_mission": Mission.objects.using(database).count(),
    }
    if any(expected_counts[table] != len(rows) for table, rows in data.items()):
        raise CommandError("Imported row counts do not match the legacy database.")


class Command(BaseCommand):
    help = "Safely imports the previous SQLite schema into the current Django schema."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--source", default=None, help="Legacy SQLite file (default: current db.sqlite3).")
        parser.add_argument("--output", default=None, help="Output database (default: replace source after backup).")

    def handle(self, *args, **options):
        source = Path(options["source"] or connections.databases["default"]["NAME"]).resolve()
        output = Path(options["output"] or source).resolve()
        if not source.is_file():
            raise CommandError(f"Legacy database not found: {source}")
        if output != source and output.exists():
            raise CommandError(f"Output database already exists: {output}")

        data = _read_legacy_database(source)
        stage = output.with_name(f"{output.name}.stage-{uuid.uuid4().hex}")
        alias = f"legacy_upgrade_{uuid.uuid4().hex}"
        database_config = connections.databases["default"].copy()
        database_config["NAME"] = str(stage)
        connections.databases[alias] = database_config
        try:
            call_command("migrate", database=alias, interactive=False, verbosity=0)
            _import_legacy_rows(data, alias)
            with connections[alias].cursor() as cursor:
                cursor.execute("PRAGMA foreign_key_check")
                if cursor.fetchall():
                    raise CommandError("The converted database has foreign-key violations.")
            connections[alias].close()

            backup = None
            if output == source:
                backup = source.with_name(
                    f"{source.name}.legacy-backup-{timezone.now():%Y%m%d-%H%M%S}"
                )
                if backup.exists():
                    raise CommandError(f"Backup already exists: {backup}")
                with closing(sqlite3.connect(str(source))) as original:
                    with closing(sqlite3.connect(str(backup))) as backup_connection:
                        original.backup(backup_connection)

            os.replace(stage, output)
            self.stdout.write(self.style.SUCCESS(
                "Legacy records imported: "
                + ", ".join(f"{table}={len(rows)}" for table, rows in data.items())
            ))
            if backup:
                self.stdout.write(f"Original database backup: {backup}")
        finally:
            connections[alias].close()
            connections.databases.pop(alias, None)
            if stage.exists():
                stage.unlink()
