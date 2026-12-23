# Política de seguridad

FolioPDF es una aplicación de escritorio **100 % offline** para Windows: ningún archivo, imagen ni texto se envía a internet y no existe telemetría.

## Versiones con soporte

| Versión | Estado |
| :--- | :--- |
| 0.4.x | Con soporte |
| < 0.4.0 | Sin soporte |

## Principios de seguridad del proyecto

- **Sin conexión de red:** no hay clientes HTTP; los enlaces externos se abren en el navegador solo por acción explícita del usuario.
- **Archivos originales intactos:** toda operación que genera un archivo usa escritura atómica sobre copia nueva.
- **Contraseñas en memoria:** las claves de PDFs protegidos viven únicamente en memoria durante la sesión y nunca se escriben en disco ni en logs.
- **OCR seguro:** Tesseract portable se ejecuta como subproceso sin `shell=True` y su integridad se valida mediante SHA-256 al empaquetar.

## Cómo reportar una vulnerabilidad

Por favor, **no abras un Issue público** para reportar fallos de seguridad.

Usa el canal privado del repositorio en GitHub:
1. Ve a **Security → Advisories → Report a vulnerability** (o directamente a [Reportar vulnerabilidad](https://github.com/ArielSebas/FolioPDF/security/advisories/new)).
2. Incluye la versión de FolioPDF, tu versión de Windows, los pasos para reproducir el problema y el impacto estimado.

Recibirás confirmación en cuanto se revise el reporte para coordinar la corrección antes de hacerlo público.