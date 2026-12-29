# Configuración

> **Estado:** Vigente
> **Última revisión:** 2026-12-22
> **Código relacionado:** `app/core/config.py`, `.env.example`

La configuración se carga con `pydantic-settings` desde el archivo `.env` ubicado
en la raíz del proyecto. Los valores por defecto viven en `app/core/config.py`.
Las variables sensibles nunca deben escribirse en el código ni en la
documentación.

## Variables

| Variable | Tipo | Valor por defecto | Descripción |
|---|---|---|---|
| `JWT_SECRET_KEY` | string | `""` | Clave compartida con el Gateway para validar JWT |
| `JWT_ALGORITHM` | string | `HS256` | Algoritmo de firma del JWT |
| `DATABASE_URL` | string | `sqlite:///./app/data/personal_finances.db` | Conexión a la base de datos |
| `AI_PROVIDER` | string | `openai` | Proveedor de IA: `openai`, `nvidia`, `gemini` u `ollama` |
| `OPENAI_API_KEY` | string | `""` | Clave de OpenAI |
| `OPENAI_MODEL` | string | `gpt-4o-mini` | Modelo de OpenAI |
| `NVIDIA_API_KEY` | string | `""` | Clave de NVIDIA NIM (`nvapi-...`) |
| `NVIDIA_BASE_URL` | string | `https://integrate.api.nvidia.com/v1` | URL OpenAI-compatible de NVIDIA |
| `NVIDIA_MODEL` | string | `nvidia/nemotron-3-ultra-550b-a55b` | Modelo de texto para generar el JSON |
| `NVIDIA_VISION_MODEL` | string | `nvidia/nemotron-3.5-super-vl-120b-a12b` | Modelo multimodal para el fallback de visión |
| `OLLAMA_BASE_URL` | string | `http://localhost:11434` | URL del servidor Ollama |
| `OLLAMA_MODEL` | string | `llava` | Modelo de Ollama |
| `GEMINI_MODEL` | string | `gemini-3.1-flash-lite` | Modelo de Gemini |
| `GEMINI_API_KEY` | string | `""` | Clave de Gemini |
| `MAX_FILE_SIZE_MB` | integer | `10` | Tamaño máximo por archivo |
| `UPLOAD_DIR` | string | `./app/data/uploads` | Directorio temporal de archivos subidos |
| `USE_MARKITDOWN` | boolean | `True` | Preprocesar PDFs/imágenes con MarkItDown |
| `MARKITDOWN_MIN_CHARS` | integer | `50` | Mínimo de caracteres para usar solo texto en la IA |
| `STATEMENT_PASSWORD` | string | `""` | Contraseña por defecto de extractos PDF |
| `OWN_ACCOUNT_KEYS` | string | `3222450443,@HAB909` | Llaves propias separadas por coma |

El prompt de extracción es genérico y no contiene datos personales del usuario;
las cuentas y categorías disponibles se toman del catálogo de la base de datos.

Los archivos de Smart Ingestion y carga masiva se guardan temporalmente en
`UPLOAD_DIR` y se eliminan automáticamente al finalizar el flujo (éxito, error o
duplicado). La deduplicación posterior usa `source_hash`, no el archivo físico.
Los archivos de extractos bancarios (`/statements`) no se eliminan.

## Proveedores de IA

### OpenAI

```env
AI_PROVIDER="openai"
OPENAI_API_KEY="sk-..."
OPENAI_MODEL="gpt-4o-mini"
```

### NVIDIA NIM (API OpenAI-compatible)

```env
AI_PROVIDER="nvidia"
NVIDIA_API_KEY="nvapi-..."
NVIDIA_BASE_URL="https://integrate.api.nvidia.com/v1"
NVIDIA_MODEL="nvidia/nemotron-3-ultra-550b-a55b"
NVIDIA_VISION_MODEL="nvidia/nemotron-3.5-super-vl-120b-a12b"
```

- `NVIDIA_MODEL` se usa cuando ya hay texto (MarkItDown/OCR) para generar el JSON.
- `NVIDIA_VISION_MODEL` se usa si una imagen no produjo texto suficiente. Si se
  deja vacío, ese caso responde error de configuración.
- Si el modelo no admite `response_format={"type": "json_object"}`, el servicio
  reintenta sin ese parámetro y el parser extrae el JSON de la respuesta.

### Gemini

```env
AI_PROVIDER="gemini"
GEMINI_API_KEY="..."
GEMINI_MODEL="gemini-3.1-flash-lite"
```

### Ollama (local)

```env
AI_PROVIDER="ollama"
OLLAMA_BASE_URL="http://localhost:11434"
OLLAMA_MODEL="llava"
```

Si el proveedor seleccionado no tiene credenciales, los endpoints de Smart
Ingestion responden `503`.

## MarkItDown

Cuando `USE_MARKITDOWN=True`, el servicio convierte PDFs e imágenes a texto
Markdown antes de llamar al modelo. Si el texto resultante tiene al menos
`MARKITDOWN_MIN_CHARS` caracteres, se envía solo texto (menos tokens); si no, se
usa el modelo de visión con la imagen completa.

MarkItDown no hace OCR de imágenes (solo lee metadatos EXIF y, opcionalmente,
genera una descripción con un LLM). Por eso, cuando el archivo es una imagen y
MarkItDown no devuelve texto suficiente, se complementa con **RapidOCR**
(`rapidocr-onnxruntime`), que extrae el texto localmente antes de decidir si se
llama al modelo de visión.

RapidOCR usa el modelo de reconocimiento latino `latin_PP-OCRv5_rec_mobile.onnx`
(conserva espacios, tildes, `ñ` y `$`). Se descarga automáticamente con
verificación SHA-256 en `app/data/models/ocr/` la primera vez que se procesa una
imagen; si no hay red, cae al modelo incluido en el paquete.

El prompt comparte el esquema JSON y las reglas de negocio, pero adapta las
instrucciones al tipo de entrada: en modo texto (MarkItDown/OCR) indica usar
únicamente el texto proporcionado, reconstruir espacios y corregir confusiones
típicas de OCR; en modo visión indica leer los campos visibles de la imagen y
tratar como `null` lo que esté borroso o no aparezca.

## Extractos bancarios (Módulo C)

```env
STATEMENT_PASSWORD="contraseña-del-pdf"
OWN_ACCOUNT_KEYS="3222450443,@HAB909"
```

- `STATEMENT_PASSWORD` se usa cuando la petición no envía `password`.
- `OWN_ACCOUNT_KEYS` identifica transferencias a cuentas propias para no
  clasificarlas como préstamos. Se comparan normalizadas (sin espacios ni
  guiones).

## Buenas prácticas

1. No versionar `.env` (ya está en `.gitignore`).
2. Rotar `JWT_SECRET_KEY` junto con el Gateway.
3. Usar claves de IA con permisos mínimos y límite de gasto.
4. En producción, definir las variables en el gestor de secretos del entorno, no
   en un archivo plano.
5. Mantener `.env.example` sincronizado con `app/core/config.py`.
