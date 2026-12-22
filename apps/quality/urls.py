from django.urls import path

from . import equipment_io, views

app_name = "quality"

urlpatterns = [
    path("", views.monitoring, name="monitoring"),
    path("sgq/", views.sgq, name="sgq"),
    path("equipment/importer/", equipment_io.equipment_import, name="equipment_import"),
    path("equipment/exporter/", equipment_io.equipment_export, name="equipment_export"),
    path("document/<int:pk>/approuver/", views.document_approve, name="document_approve"),
    path("nonconformity/<int:pk>/fiche/", views.nonconformity_sheet, name="nonconformity_sheet"),
    path("nonconformity/<int:pk>/valider/", views.nonconformity_validate, name="nonconformity_validate"),
    *[url for crud in views.CRUDS for url in crud.urls()],
]
