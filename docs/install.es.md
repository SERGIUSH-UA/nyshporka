# Instalar Nyshporka

Para [buscar en línea](https://nyshporka.online/es/zapyt) basta el navegador. Si quieres trabajar con tus escaneos en Windows, sigue estos pasos.

1. Instala [Git para Windows](https://git-scm.com/downloads/win).
2. Descarga el [instalador](https://github.com/SERGIUSH-UA/nyshporka/releases/latest/download/nyshporka-setup.exe) y elige el idioma. Para leer manuscritos, elige la instalación completa.
3. Selecciona una carpeta con espacio para los escaneos y los modelos, fuera de OneDrive.
4. Abre una ventana nueva de PowerShell. Comprueba la instalación con `nysh doctor` y abre la aplicación con `nysh serve`.

## Conectar un asistente { #pomichnyk }

Abre la carpeta de trabajo en Claude Desktop o Codex con acceso a los archivos locales. Para empezar, pide «Comprueba la instalación de Nyshporka y dime con qué documento puedo empezar». Revisa las operaciones solicitadas antes de autorizarlas.

## Actualizaciones { #onovyty }

Ejecuta `nysh update` y después `nysh migrate`. [Si algo falla](faq.md).

[Guía completa en ucraniano](https://nyshporka.online/docs/install/)
