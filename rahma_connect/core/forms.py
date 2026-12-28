
from datetime import date
from django import forms
from django.contrib.auth.password_validation import validate_password
from django.utils.translation import gettext_lazy as _
from . import data as db
from .models import Don, Utilisateur
from .services import ROLES_INSCRIPTION, VALEURS_PAR_DEFAUT
from .services.matching import LABELS
from .services.parametres import DELAI_RELANCE_MAX
from .services.geo import coordonnees_ville


class CategorieField(forms.ModelChoiceField):
    def label_from_instance(self, categorie):
        return _(categorie.nom)


def category_field(label):
    """Liste déroulante des catégories actives (renvoie un objet Categorie)."""
    return CategorieField(label=label, queryset=db.categories_actives(), empty_label=None)


PRIORITY_CHOICES = [(code, label) for code, (label, _) in db.PRIORITY.items()]


def _valider_mot_de_passe(form, champ, mot_de_passe, user):
    """Applique AUTH_PASSWORD_VALIDATORS (mêmes règles que l'API mobile)."""
    try:
        validate_password(mot_de_passe, user)
    except forms.ValidationError as exc:
        form.add_error(champ, exc)


class StyledForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input")


def lieu_widget(**attrs):
    """Champ texte « ville / lieu » : app.js y ajoute le bouton « Utiliser ma position »."""
    return forms.TextInput(attrs={"data-geo": "1", "list": "villes-tn", "autocomplete": "off", **attrs})


class CoordonneesMixin(forms.Form):
    """
    Latitude / longitude cachées (BF9), remplies par le bouton « Utiliser ma position ».
    Sans GPS, on les déduit du nom de ville saisi (cf. services.geo.VILLES_TN).
    `champ_lieu` : nom du champ texte qui décrit le lieu.
    """

    champ_lieu = "localisation"

    latitude = forms.DecimalField(required=False, max_digits=9, decimal_places=6,
                                  min_value=-90, max_value=90, widget=forms.HiddenInput)
    longitude = forms.DecimalField(required=False, max_digits=9, decimal_places=6,
                                   min_value=-180, max_value=180, widget=forms.HiddenInput)

    def clean(self):
        data = super().clean()
        lat, lon = data.get("latitude"), data.get("longitude")
        if lat is None or lon is None:
            lat, lon = coordonnees_ville(data.get(self.champ_lieu)) or (None, None)
        data["latitude"], data["longitude"] = lat, lon
        return data

    def coordonnees(self):
        """{latitude, longitude} si elles sont connues, sinon {} (pour ne pas effacer l'existant)."""
        lat, lon = self.cleaned_data.get("latitude"), self.cleaned_data.get("longitude")
        return {} if lat is None or lon is None else {"latitude": lat, "longitude": lon}


class LoginForm(StyledForm):
    email = forms.EmailField(label=_("Adresse e-mail"))
    mot_de_passe = forms.CharField(label=_("Mot de passe"), widget=forms.PasswordInput)


class RegisterForm(CoordonneesMixin, StyledForm):
    champ_lieu = "ville"

    nom = forms.CharField(label=_("Nom complet ou de l'organisme"), max_length=80)
    email = forms.EmailField(label=_("Adresse e-mail"))
    telephone = forms.CharField(label=_("Téléphone"), max_length=20)
    ville = forms.CharField(label=_("Ville"), max_length=80, widget=lieu_widget(placeholder=_("Ex. Tunis, Sfax, La Marsa")))
    role = forms.ChoiceField(
        label=_("Je m'inscris comme"),
        choices=ROLES_INSCRIPTION,
    )
    # Champs propres aux associations (affichés seulement si rôle = association,
    # cf. data-role dans register.html). L'admin s'en sert pour vérifier l'association.
    numero_enregistrement = forms.CharField(
        label=_("Numéro d'enregistrement (RNE / JORT)"), max_length=50, required=False,
        widget=forms.TextInput(attrs={"data-role": "association"}),
    )
    description = forms.CharField(
        label=_("Présentation de l'association"), required=False,
        widget=forms.Textarea(attrs={"rows": 3, "data-role": "association"}),
    )
    mot_de_passe = forms.CharField(label=_("Mot de passe"), min_length=8, widget=forms.PasswordInput)
    confirmation = forms.CharField(label=_("Confirmer le mot de passe"), widget=forms.PasswordInput)

    def clean(self):
        data = super().clean()
        if data.get("role") == Utilisateur.Role.ASSOCIATION and not data.get("numero_enregistrement", "").strip():
            self.add_error("numero_enregistrement", _("Le numéro d'enregistrement est obligatoire pour une association."))
        if data.get("mot_de_passe") != data.get("confirmation"):
            self.add_error("confirmation", _("Les deux mots de passe ne sont pas identiques."))
        elif data.get("mot_de_passe"):
            candidat = Utilisateur(email=data.get("email", ""), nom=data.get("nom", ""))
            _valider_mot_de_passe(self, "mot_de_passe", data["mot_de_passe"], candidat)
        return data

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if Utilisateur.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_("Cette adresse e-mail est déjà utilisée."))
        return email


class ProfilForm(CoordonneesMixin, StyledForm):
    """Formulaire de modification du profil — commun à tous les rôles."""
    champ_lieu = "ville"

    nom = forms.CharField(label=_("Nom complet"), max_length=80)
    email = forms.EmailField(label=_("Adresse e-mail"))
    telephone = forms.CharField(label=_("Téléphone"), max_length=20, required=False)
    ville = forms.CharField(label=_("Ville"), max_length=80, required=False, widget=lieu_widget())

    # Champs mot de passe facultatifs : on ne change que si l'utilisateur remplit
    mot_de_passe_actuel = forms.CharField(
        label=_("Mot de passe actuel"),
        widget=forms.PasswordInput,
        required=False,
    )
    nouveau_mot_de_passe = forms.CharField(
        label=_("Nouveau mot de passe"),
        widget=forms.PasswordInput,
        min_length=8,
        required=False,
    )
    confirmation_mot_de_passe = forms.CharField(
        label=_("Confirmer le nouveau mot de passe"),
        widget=forms.PasswordInput,
        required=False,
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        # On garde l'utilisateur pour valider l'e-mail unique et le mot de passe actuel
        self._user = user
        if user is not None and user.role == Utilisateur.Role.ASSOCIATION:
            self.fields["numero_enregistrement"] = forms.CharField(
                label=_("Numéro d'enregistrement (RNE / JORT)"), max_length=50,
                widget=forms.TextInput(attrs={"class": "input"}),
            )
            self.fields["description"] = forms.CharField(
                label=_("Présentation de l'association"), required=False,
                widget=forms.Textarea(attrs={"class": "input", "rows": 3}),
            )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        # Autoriser l'e-mail actuel, refuser un e-mail déjà pris par quelqu'un d'autre
        if self._user and email != self._user.email.lower():
            if Utilisateur.objects.filter(email__iexact=email).exists():
                raise forms.ValidationError(_("Cette adresse e-mail est déjà utilisée."))
        return email

    def clean(self):
        data = super().clean()
        nouveau = data.get("nouveau_mot_de_passe")
        confirmation = data.get("confirmation_mot_de_passe")
        actuel = data.get("mot_de_passe_actuel")

        # Si l'utilisateur veut changer son mot de passe
        if nouveau:
            if not actuel:
                self.add_error("mot_de_passe_actuel", _("Entrez votre mot de passe actuel pour le modifier."))
            elif self._user and not self._user.check_password(actuel):
                self.add_error("mot_de_passe_actuel", _("Mot de passe actuel incorrect."))
            if nouveau != confirmation:
                self.add_error("confirmation_mot_de_passe", _("Les deux nouveaux mots de passe ne correspondent pas."))
            else:
                _valider_mot_de_passe(self, "nouveau_mot_de_passe", nouveau, self._user)
        return data


class DonationForm(CoordonneesMixin, StyledForm):
    categorie = category_field(_("Catégorie"))
    titre = forms.CharField(label=_("Titre du don"), max_length=80)
    description = forms.CharField(label=_("Description"), widget=forms.Textarea(attrs={"rows": 3}))
    quantite = forms.IntegerField(label=_("Quantité"), min_value=1, initial=1)
    etat = forms.ChoiceField(label=_("État"), choices=Don.Etat.choices)
    localisation = forms.CharField(label=_("Localisation (ville ou quartier)"), max_length=80, widget=lieu_widget())
    date_limite = forms.DateField(
        label=_("Date limite d'utilisation (facultatif)"),
        required=False,
        # <input type="date"> exige AAAA-MM-JJ, quelle que soit la langue.
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    # Validation complète (taille, format, nettoyage EXIF) dans services.photos.
    photo = forms.ImageField(
        label=_("Photo (facultatif, JPEG/PNG/WEBP, 5 Mo max)"),
        required=False,
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    def __init__(self, *args, edition=False, **kwargs):
        super().__init__(*args, **kwargs)
        if edition:
            self.fields["photo"].label = _("Remplacer la photo (facultatif)")
            self.fields["supprimer_photo"] = forms.BooleanField(
                label=_("Supprimer la photo actuelle"), required=False,
                widget=forms.CheckboxInput(attrs={"class": "checkbox"}),
            )

    def clean_date_limite(self):
        value = self.cleaned_data.get("date_limite")
        if value and value < date.today():
            raise forms.ValidationError(_("La date limite ne peut pas être dans le passé."))
        return value


class HelpRequestForm(CoordonneesMixin, StyledForm):
    categorie = category_field(_("Type de ressource"))
    titre = forms.CharField(label=_("Ressource souhaitée"), max_length=80)
    description = forms.CharField(label=_("Détails"), widget=forms.Textarea(attrs={"rows": 3}))
    quantite = forms.IntegerField(label=_("Quantité"), min_value=1, initial=1)
    motif = forms.CharField(label=_("Motif de la demande"), max_length=200)
    priorite = forms.ChoiceField(label=_("Urgence"), choices=PRIORITY_CHOICES, initial="MOYENNE")
    localisation = forms.CharField(label=_("Votre ville ou quartier"), max_length=80, widget=lieu_widget())



class NeedForm(StyledForm):
    """Formulaire pour qu'une association déclare un besoin."""
    categorie = category_field(_("Catégorie"))
    description = forms.CharField(label=_("Description du besoin"), max_length=200)
    quantite = forms.IntegerField(label=_("Quantité"), min_value=1, initial=1)
    priorite = forms.ChoiceField(label=_("Priorité"), choices=PRIORITY_CHOICES, initial="MOYENNE")
    localisation = forms.CharField(label=_("Lieu de livraison"), max_length=80)



class MotDePasseOublieForm(StyledForm):
    """Formulaire pour demander la réinitialisation de mot de passe."""
    # Pas de vérification d'existence : on ne révèle pas quels e-mails sont inscrits.
    email = forms.EmailField(label=_("Votre adresse e-mail"))


class ReinitialisationMotDePasseForm(StyledForm):
    """Formulaire pour saisir un nouveau mot de passe."""
    nouveau_mot_de_passe = forms.CharField(label=_("Nouveau mot de passe"), min_length=8, widget=forms.PasswordInput)
    confirmation = forms.CharField(label=_("Confirmer le nouveau mot de passe"), widget=forms.PasswordInput)

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._user = user

    def clean(self):
        data = super().clean()
        if data.get("nouveau_mot_de_passe") != data.get("confirmation"):
            self.add_error("confirmation", _("Les deux mots de passe ne correspondent pas."))
        elif data.get("nouveau_mot_de_passe"):
            _valider_mot_de_passe(self, "nouveau_mot_de_passe", data["nouveau_mot_de_passe"], self._user)
        return data


class StockForm(StyledForm):
    """Formulaire pour créer un article dans le stock associatif."""
    nom = forms.CharField(label=_("Ressource / article"), max_length=80)
    categorie = category_field(_("Catégorie"))
    quantite_actuelle = forms.IntegerField(label=_("Quantité initiale"), min_value=0, initial=0)
    stock_min = forms.IntegerField(label=_("Seuil minimum (alerte)"), min_value=0, initial=5)
    stock_max = forms.IntegerField(label=_("Capacité maximale (0 = illimité)"), min_value=0, initial=100)


class CategoryForm(StyledForm):
    """Formulaire pour ajouter une catégorie de ressources."""
    nom = forms.CharField(label=_("Nom de la catégorie"), max_length=80)
    description = forms.CharField(label=_("Description (facultatif)"), max_length=200, required=False)


class ParametresForm(StyledForm):
    """Paramètres de la plateforme. La somme des poids est vérifiée par le service."""
    poids_compatibilite = forms.IntegerField(
        label=LABELS["compatibilite"], min_value=0, max_value=100,
        help_text=_("Le produit proposé ressemble à celui qui est demandé."))
    poids_urgence = forms.IntegerField(
        label=LABELS["urgence"], min_value=0, max_value=100, help_text=_("La priorité de la demande."))
    poids_distance = forms.IntegerField(
        label=LABELS["distance"], min_value=0, max_value=100, help_text=_("Le don est proche de l'association."))
    poids_quantite = forms.IntegerField(
        label=LABELS["quantite"], min_value=0, max_value=100, help_text=_("Le don couvre la quantité demandée."))
    poids_historique = forms.IntegerField(
        label=LABELS["historique"], min_value=0, max_value=100,
        help_text=_("La demande attend depuis longtemps, ou le don doit être utilisé vite."))
    delai_relance_heures = forms.IntegerField(
        label=_("Délai de relance (heures)"), min_value=1, max_value=DELAI_RELANCE_MAX,
        help_text=_("Une livraison sans changement depuis ce délai est marquée « À relancer »."))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nom, champ in self.fields.items():
            champ.defaut = VALEURS_PAR_DEFAUT[nom]
            if nom.startswith("poids_"):
                champ.widget.attrs["data-poids"] = "1"

    def champs_poids(self):
        return [champ for champ in self if champ.name.startswith("poids_")]


class SignalementForm(StyledForm):
    """Formulaire de signalement d'un problème."""
    motif = forms.CharField(label=_("Motif du signalement"), max_length=120)
    description = forms.CharField(
        label=_("Détails (facultatif)"), required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
