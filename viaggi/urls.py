from datetime import date

from django.urls import path, register_converter

from . import views


class DateConverter:
    regex = r"\d{4}-\d{2}-\d{2}"
    to_python = staticmethod(date.fromisoformat)
    to_url = staticmethod(date.isoformat)


register_converter(DateConverter, "data")

urlpatterns = [
    path("", views.home, name="home"),
    path("viaggi/nuovo/", views.trip_edit, name="trip_new"),
    path("viaggi/<int:pk>/", views.trip, name="trip"),
    path("viaggi/<int:pk>/modifica/", views.trip_edit, name="trip_edit"),
    path("viaggi/<int:pk>/elimina/", views.trip_delete, name="trip_delete"),
    path("viaggi/<int:pk>/giorni/<data:date>/", views.day_save, name="day_save"),
    path("viaggi/<int:pk>/notti/<data:date>/nuova/", views.stay_new, name="stay_new"),
    path("proposte/<int:pk>/", views.stay_edit, name="stay_edit"),
    path("proposte/<int:pk>/prenotato/", views.stay_book, name="stay_book"),
    path("proposte/<int:pk>/elimina/", views.stay_delete, name="stay_delete"),
    path("tipi/", views.kinds_save, name="kinds_save"),
    path("eventi/nuovo/", views.event_edit, name="event_new"),
    path("eventi/<int:pk>/", views.event_edit, name="event_edit"),
    path("eventi/<int:pk>/elimina/", views.event_delete, name="event_delete"),
    path("calendario/", views.calendar, name="calendar"),
    path("foto/<str:name>", views.photo, name="photo"),
    path("entra/", views.login, name="login"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
]
