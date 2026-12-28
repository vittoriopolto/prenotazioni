"""/admin: solo le persone. Ci si entra con la password del sito, senza account."""
from django import forms
from django.contrib import admin
from django.utils.html import format_html

from .models import Person, next_color


class SiteAdmin(admin.AdminSite):
    site_header = site_title = "Prenotazioni"
    index_title = "Gestione"

    def has_permission(self, request):
        # Chi arriva qui ha già passato PasswordMiddleware.
        return True


class PersonForm(forms.ModelForm):
    class Meta:
        widgets = {"color": forms.TextInput(attrs={"placeholder": "#1d4ed8"})}


site = SiteAdmin()


@admin.register(Person, site=site)
class PersonAdmin(admin.ModelAdmin):
    form = PersonForm
    fields = ["name", "color", "has_filter"]
    list_display = ["name", "square", "has_filter"]

    def get_changeform_initial_data(self, request):
        return {"color": next_color()}

    @admin.display(description="Colore")
    def square(self, person):
        return format_html(
            '<b style="display:inline-block;width:24px;line-height:24px;border-radius:6px;text-align:center;'
            'background:{};color:{}">{}</b> {}', person.color, person.text, person.initial, person.color,
        )

    def _allowed(self, request, obj=None):
        return True

    has_module_permission = has_view_permission = has_add_permission = _allowed
    has_change_permission = has_delete_permission = _allowed

    # Il registro delle modifiche vuole un account: qui non ce ne sono.
    def log_addition(self, *args):
        pass

    log_change = log_deletions = log_addition
