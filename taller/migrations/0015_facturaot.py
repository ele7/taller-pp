from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("taller", "0014_diagnostico_equipo"),
    ]

    operations = [
        migrations.CreateModel(
            name="FacturaOT",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("numero", models.CharField(max_length=40, verbose_name="N° de factura")),
                ("fecha", models.DateField(verbose_name="Fecha de factura")),
                ("notas", models.TextField(blank=True, verbose_name="Notas")),
                ("creado", models.DateTimeField(auto_now_add=True)),
                ("ot", models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="factura",
                    to="taller.ot",
                )),
            ],
            options={
                "verbose_name": "factura",
                "verbose_name_plural": "facturas",
            },
        ),
    ]
