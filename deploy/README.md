# Fase 0 · Despliegue de referencia

La configuración local sigue usando SQLite cuando `DATABASE_URL` está vacía.
Se puede copiar `.env.example` a `.env` en la raíz. Django carga el archivo
automáticamente y las variables del proceso tienen prioridad sobre la misma
clave. Las claves antiguas `DJANGO_*` siguen disponibles como alternativa para
instalaciones existentes. Mantén `.env` fuera de Git y con permisos restringidos.

## Configurar el VPS

Usa `DEBUG=0`, una `SECRET_KEY` generada para el VPS, el dominio explícito en
`ALLOWED_HOSTS`, el origen HTTPS en `CSRF_TRUSTED_ORIGINS` y la URL de PostgreSQL
en `DATABASE_URL`. Codifica los caracteres especiales de usuario y contraseña
como componentes de URL. Para el socket privado y Nginx de este ejemplo, activa
`SECURE_PROXY_SSL_HEADER=1`. Nginx sobrescribe el encabezado con su propio
esquema. Las cookies seguras y la redirección HTTPS se activan con `DEBUG=0`;
pueden configurarse con `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` y
`SECURE_SSL_REDIRECT`.

Para WeasyPrint 70 en Ubuntu con paquetes Python precompilados:

```sh
sudo apt install python3-venv python3-pip libpango-1.0-0 libpangoft2-1.0-0 \
  libharfbuzz0b libharfbuzz-subset0 fonts-dejavu-core
python -m pip install -r deploy/requirements.txt
python -m weasyprint --info
```

Si se compilan dependencias Python desde código fuente, pueden hacer falta
`libffi-dev`, `libjpeg-dev` y `libopenjp2-7-dev`. Instala además
`postgresql-client` compatible con la versión del servidor para los respaldos.
[Dependencias oficiales de WeasyPrint para Ubuntu](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#ubuntu-20-04).

Antes de cada despliegue ejecuta obligatoriamente:

```sh
python scripts/verificar_despliegue.py
python manage.py check --deploy
python manage.py collectstatic --noinput
```

Revisa las advertencias de `check --deploy` en el entorno final, incluyendo
HSTS. Ajusta el usuario de servicio, el dominio y las rutas de certificados en
`taller.service` y `taller.nginx.conf`. El usuario de Nginx necesita acceso al
socket `/run/taller/gunicorn.sock` y lectura de `staticfiles/`. Valida la
configuración con `systemd-analyze verify` y `nginx -t` en Ubuntu antes de
activar cualquiera de los servicios.

Las fotos de recepción y los PDF emitidos se guardan como binarios en la base,
en `FotoRecepcion.contenido` y `DocumentoOT.pdf`. Sus rutas Django se mantienen.
`/media/` queda configurado para futuros archivos, con acceso interno en
Nginx para que Django pueda autorizar una descarga antes de delegarla.

## Ensayar SQLite → PostgreSQL

Hazlo primero con una base PostgreSQL nueva y vacía. Para el corte definitivo
pon el taller en mantenimiento durante la copia y la comparación. Conserva
SQLite y sus respaldos hasta validar el cambio. Ejecuta desde la raíz con el
entorno virtual activo. Este ejemplo Bash usa `sqlite3` y un directorio temporal
privado porque el fixture incluye datos personales, cuentas y documentos.

```sh
set -euo pipefail
umask 077
tmp=$(mktemp -d)
sqlite3 db.sqlite3 ".backup '$tmp/origen.sqlite3'"
origen="sqlite:///$tmp/origen.sqlite3"
DATABASE_URL="$origen" python scripts/verificar_despliegue.py
DATABASE_URL="$origen" python -X utf8 manage.py dumpdata --all --natural-foreign \
  --exclude contenttypes --exclude auth.permission --exclude sessions.session \
  --format=jsonpreciso --output "$tmp/datos.jsonpreciso"
DATABASE_URL="$origen" python manage.py verificar_datos > "$tmp/origen.json"

# A partir de aquí, DATABASE_URL debe ser la URL de la PostgreSQL vacía.
# Configúrala fuera del historial de la terminal o en el .env protegido.
python manage.py shell -c 'from django.db import connection; assert connection.vendor == "postgresql", "Configura DATABASE_URL para PostgreSQL"'
python manage.py migrate
python manage.py loaddata "$tmp/datos.jsonpreciso"
python manage.py verificar_datos > "$tmp/destino.json"
diff -u "$tmp/origen.json" "$tmp/destino.json"
```

El formato `jsonpreciso` conserva los microsegundos de las fechas de registro.
La comparación revisa conteos de clientes, máquinas, OT, líneas y documentos,
entre los demás modelos de Taller. Comprueba todos los importes por OT y las
huellas de registros, incluyendo folios, códigos QR, costos, fotos y los bytes
de los PDF. Los permisos de modelo y tipos de contenido los recrea Django.
Si se administraron permisos manuales fuera de las migraciones, revísalos
antes de exportar. Las sesiones se renuevan con un nuevo inicio de sesión.

En el ensayo abre una OT anterior, descarga su PDF original, prueba el QR e
inicia sesión con un usuario operativo. Crea una OT de prueba en el destino
del ensayo para verificar folios y secuencias. Si la comparación falla,
mantén SQLite como origen y repite sobre otra base PostgreSQL vacía después
de resolver la diferencia. Resguarda o elimina el fixture temporal al terminar.

## Respaldo diario

Programa `bash /srv/taller/deploy/respaldo.sh` una vez al día, por ejemplo a las
03:00 con cron. Usa una cuenta con acceso de lectura a PostgreSQL y a `media/`,
y escritura al directorio de respaldos. Define `PGSERVICE` con un servicio
libpq y guarda su contraseña en un archivo `pgpass` de permisos `0600`.
Se pueden configurar `TALLER_APP_DIR` y `TALLER_BACKUP_DIR`; por defecto son
`/srv/taller` y `/var/backups/taller`.

Cada ejecución guarda un `pg_dump` en formato custom y un archivo comprimido
de `media/`, comprobados antes de publicar el respaldo. Se conservan 30 días.
Prueba la restauración con `pg_restore --exit-on-error --no-owner --dbname`
apuntando a una base vacía de ensayo y extrae `media.tar.gz` en un directorio
de ensayo. El respaldo de base ya incluye las fotos y PDF actuales.
