"""Il calendario dei viaggi: mesi, celle colorate e box, già pronti per la pagina."""
from calendar import monthrange
from collections import namedtuple
from datetime import date

from django.urls import reverse
from django.utils.formats import date_format

# Sfondo e testo.
COLORS = [
    ("#2c4688", "#fff"), ("#f5c24c", "#17343b"), ("#2f7a62", "#fff"), ("#e58a70", "#17343b"),
    ("#8cc4d8", "#17343b"), ("#8a4f7d", "#fff"), ("#bcd07c", "#17343b"),
]
MONTHS_AHEAD = 12
# Una data scritta male non deve generare una pagina infinita.
MAX_MONTHS_AHEAD, MAX_MONTHS_BACK = 60, 120

Item = namedtuple("Item", "name place start end url people background text entry")
Cell = namedtuple("Cell", "date column classes style url label")
Box = namedtuple("Box", "item row")
Month = namedtuple("Month", "first cells boxes")


def _index(day):
    return day.year * 12 + day.month - 1


def build_items(*groups):
    """Viaggi ed eventi in ordine di data, ognuno con un colore diverso dai vicini."""
    # Il colore parte dal numero di riga: aggiungerne uno non ricolora tutti gli altri.
    # Si colora prima di filtrare per persona: togliendo una spunta i colori restano quelli.
    items = []
    entries = [(entry, shift) for shift, group in enumerate(groups) for entry in group]
    for entry, shift in sorted(entries, key=lambda e: (e[0].start, e[0].end, e[1], e[0].pk)):
        near = {i.background for n, i in enumerate(items) if n >= len(items) - 2 or i.end >= entry.start}
        choices = [COLORS[(entry.pk + shift * 3 + n) % len(COLORS)] for n in range(len(COLORS))]
        color = next((c for c in choices if c[0] not in near), choices[0])
        items.append(Item(entry.title, entry.place, entry.start, entry.end, entry.get_absolute_url(),
                          list(entry.participants.all()), *color, entry))
    return items


def _cell(day, column, last, today, items):
    here = [i for i in items if i.start <= day <= i.end]
    classes, style = ["g"], ""
    if column > 5:
        classes.append("fs")
    if day == today:
        classes.append("oggi")
    elif day < today:
        classes.append("passato")
    if here:
        classes.append("pieno")
        style = f"--c:{here[0].background};--t:{here[0].text}"
        if len(here) > 1:
            classes.append("doppio")
            step = 100 / len(here)
            bands = ",".join(f"{i.background} {n * step:.0f}% {(n + 1) * step:.0f}%" for n, i in enumerate(here))
            style = f"background:linear-gradient(135deg,{bands})"
        opens = all(i.start == day for i in here)
        closes = all(i.end == day for i in here)
    else:
        opens, closes = column == 6, False
    if opens or column == 1 or day.day == 1:
        classes.append("apre")
    if closes or column == 7 or day.day == last:
        classes.append("chiude")
    return Cell(
        day, column, " ".join(classes), style,
        here[0].url if here else f"{reverse('trip_new')}?dal={day.isoformat()}",
        f"{date_format(day, 'j F').lower()}: {', '.join(i.name for i in here) or 'libero'}",
    )


def build_month(index, today, items):
    year, month = divmod(index, 12)
    first = date(year, month + 1, 1)
    last = monthrange(year, month + 1)[1]
    end = first.replace(day=last)
    items = [i for i in items if i.start <= end and i.end >= first]
    empty = first.weekday()
    cells = [_cell(first.replace(day=n), (empty + n - 1) % 7 + 1, last, today, items) for n in range(1, last + 1)]
    # Chi continua dal mese prima ha di nuovo il box, all'altezza della prima settimana.
    boxes = [Box(i, (empty + max(i.start, first).day - 1) // 7) for i in items]
    return Month(first, cells, boxes)


def build_calendar(items, today, with_past=False):
    """I mesi da mostrare, e se prima di questo mese c'è qualcosa di nascosto."""
    now = _index(today)
    first = min([now, *(_index(i.start) for i in items)]) if with_past else now
    last = max([now + MONTHS_AHEAD, *(_index(i.end) for i in items)])
    months = [build_month(n, today, items)
              for n in range(max(first, now - MAX_MONTHS_BACK), min(last, now + MAX_MONTHS_AHEAD) + 1)]
    has_past = any(_index(i.start) < now for i in items)
    return months, has_past and not with_past
