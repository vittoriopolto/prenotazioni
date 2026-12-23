from django import template

register = template.Library()


@register.filter
def euro(value):
    """1.234,50 € oppure 350 €, senza decimali quando sono zero."""
    if value is None:
        return ""
    text = f"{value:,.2f}".translate(str.maketrans(",.", ".,"))
    return f"{text.removesuffix(',00')} €"
