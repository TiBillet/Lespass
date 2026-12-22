"""
Filtres de liste partagés par plusieurs modules d'admin.
/ List filters shared by several admin modules.

LOCALISATION : Administration/admin/filtres.py

Ce module n'importe rien d'Administration/admin_tenant.py : admin_tenant.py importe les
modules d'Administration/admin/, l'import en retour serait circulaire.
/ Never import from admin_tenant.py here: it would be a circular import.
"""

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.validators import EMPTY_VALUES
from django.utils.translation import gettext_lazy as _
from unfold.contrib.filters.admin import RangeDateTimeFilter
from unfold.utils import parse_datetime_str

from BaseBillet.models import Configuration


class RangeDateTimeFilterWithTimeZone(RangeDateTimeFilter):
    """
    Filtre « du … au … » sur une date et heure, à l'heure du lieu.
    / "From … to …" filter on a datetime, in the venue's time zone.

    LOCALISATION : Administration/admin/filtres.py

    Le filtre d'Unfold lit les dates saisies sans fuseau horaire. On leur colle le fuseau
    du lieu (Configuration) : sinon « 20 h » serait compris comme 20 h UTC.
    / Unfold's filter reads naive datetimes; we attach the venue's time zone.

    Utilisé par EventAdmin, VenteAdmin (Administration/admin_tenant.py)
    et PublicationAdmin (Administration/admin/reseaux_sociaux.py).
    """

    def queryset(self, request, queryset):
        filters = {}

        # Le fuseau horaire du lieu
        # / The venue's time zone
        config = Configuration.get_solo()
        new_timezone = config.get_tzinfo()

        date_value_from = self.used_parameters.get(f"{self.parameter_name}_from_0")
        time_value_from = self.used_parameters.get(f"{self.parameter_name}_from_1")

        date_value_to = self.used_parameters.get(f"{self.parameter_name}_to_0")
        time_value_to = self.used_parameters.get(f"{self.parameter_name}_to_1")

        if date_value_from not in EMPTY_VALUES and time_value_from not in EMPTY_VALUES:
            # On ajoute le fuseau du lieu à la date saisie
            # / Add the venue's time zone to the entered datetime
            value_from = parse_datetime_str(
                f"{date_value_from} {time_value_from}"
            ).replace(tzinfo=new_timezone)
            filters[f"{self.parameter_name}__gte"] = value_from

        if date_value_to not in EMPTY_VALUES and time_value_to not in EMPTY_VALUES:
            # On ajoute le fuseau du lieu à la date saisie
            # / Add the venue's time zone to the entered datetime
            value_to = parse_datetime_str(
                f"{date_value_to} {time_value_to}"
            ).replace(tzinfo=new_timezone)
            filters[f"{self.parameter_name}__lte"] = value_to

        try:
            return queryset.filter(**filters)
        except (ValueError, ValidationError):
            return None


class ArchiveFilter(admin.SimpleListFilter):
    """
    Filtre « Archivé » : la liste cache les objets archivés, sauf si on les demande.
    / "Archived" filter: the list hides archived objects unless asked for.

    LOCALISATION : Administration/admin/filtres.py

    - « Non archivés » (par défaut) : seulement les objets non archivés ;
    - « Archivés » : seulement les objets archivés ;
    - « Tous » : les deux.

    Pour un modèle dont le champ s'appelle `archive`. Si le champ s'appelle `archived`,
    utiliser ArchivedFilter, plus bas.
    / For models whose field is named `archive`. See ArchivedFilter for `archived`.
    """

    title = _("Archivé")
    parameter_name = "archive"
    nom_du_champ = "archive"

    def lookups(self, request, model_admin):
        return [
            ("yes", _("Archivés")),
            ("all", _("Tous")),
        ]

    def choices(self, changelist):
        # Django nomme « Tous » le choix par défaut (aucune valeur). Ici, ce choix cache
        # les archivés : on l'appelle donc « Non archivés ».
        # / Django labels the default choice "All"; here it hides archived objects.
        choix_du_filtre = list(super().choices(changelist))
        choix_du_filtre[0]["display"] = _("Non archivés")
        return choix_du_filtre

    def queryset(self, request, queryset):
        objets_archives_seulement = {self.nom_du_champ: True}
        value = self.value()
        if value is None:
            return queryset.exclude(**objets_archives_seulement)
        if value == "yes":
            return queryset.filter(**objets_archives_seulement)
        return queryset


class ArchivedFilter(ArchiveFilter):
    """
    Le même filtre, pour un modèle dont le champ s'appelle `archived`.
    / Same filter, for models whose field is named `archived`.

    LOCALISATION : Administration/admin/filtres.py
    """

    parameter_name = "archived"
    nom_du_champ = "archived"
