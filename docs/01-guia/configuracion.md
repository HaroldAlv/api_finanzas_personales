# Configuración

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/core/config.py`, `.env.example`

La configuración se carga con `pydantic-settings` desde el archivo `.env` ubicado
en la raíz del proyecto. Los valores por defecto viven en `app/core/config.py`.
Las variables sensibles nunca deben escribirse en el código ni en la
documentación.

## Variables

| Variable | Tipo | Valor por defecto | Descripción |
|---|---|---|---|
| `USER_FULL_NAME` | string | `Harold Andrés Aguilar Beltrán` | Nombre usado como `name_from` por defecto |
| `USER_ACCOUNT_NUMBER` | string | `24103557076` | Número de cuenta propio para el prompt de IA |
| `JWT_SECRET_KEY` | string | `""` | Clave compartida con el Gateway para validar JWT |
| `JWT_ALGORITHM` | string | `HS256` | Algoritmo de firma del JWT |
| `DATABASE_URL` | string | `sqlite:///./app/data/personal_finances.db` | Conexión a la base de datos |
| `AI_PROVIDER` | string | `openai` | Proveedor de IA: `openai`, `gemini` u `ollama` |
| `OPENAI_API_KEY` | string | `""` | Clave de OpenAI |
| `OPENAI_MODEL` | string | `gpt-4o-mini` | Modelo de OpenAI |
| `OLLAMA_BASE_URL` | string | `http://localhost:11434` | URL del servidor Ollama |
| `OLLAMA_MODEL` | string | `llava` | Modelo de Ollama |
| `GEMINI_MODEL` | string | `gemini-3.1-flash-lite` | Modelo de Gemini |
| `GEMINI_API_KEY` | string | `""` | Clave de Gemini |
| `MAX_FILE_SIZE_MB` | integer | `10` | Tamaño máximo por archivo |
| `UPLOAD_DIR` | string | `./app/data/uploads` | Directorio de archivos subidos |
| `USE_MARKITDOWN` | boolean | `True` | Preprocesar PDFs/imágenes con MarkItDown |
| `MARKITDOWN_MIN_CHARS` | integer | `50` | Mínimo de caracteres para usar solo texto en la IA |
| `STATEMENT_PASSWORD` | string | `""` | Contraseña por defecto de extractos PDF |
| `OWN_ACCOUNT_KEYS` | string | `3222450443,@HAB909` | Llaves propias separadas por coma |

## Proveedores de IA

### OpenAI

```env
AI_PROVIDER="openai"
OPENAI_API_KEY="sk-..."
OPENAI_MODEL="gpt-4o-mini"
```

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
