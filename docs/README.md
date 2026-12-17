# Documentación — PersonalFinances API

Índice y convenciones de la documentación del microservicio.

## Índice

| Documento | Tipo | Estado | Última revisión |
|---|---|---|---|
| [Contexto: sistema Punto Kontable](00-contexto/sistema-punto-kontable.md) | Contexto externo | Vigente | 2026-12-15 |
| [Instalación](01-guia/instalacion.md) | Guía | Vigente | 2026-12-15 |
| [Configuración](01-guia/configuracion.md) | Referencia | Vigente | 2026-12-15 |
| [Base de datos](01-guia/base-de-datos.md) | Guía | Vigente | 2026-12-15 |
| [Pruebas](01-guia/pruebas.md) | Guía | Vigente | 2026-12-16 |
| [Visión general](02-arquitectura/vision-general.md) | Arquitectura | Vigente | 2026-12-15 |
| [Modelos de datos](02-arquitectura/modelos-de-datos.md) | Arquitectura | Vigente | 2026-12-15 |
| [Seguridad multi-tenant](02-arquitectura/seguridad-multitenant.md) | Arquitectura | Vigente | 2026-12-15 |
| [Convenciones de API](03-api/README.md) | Referencia | Vigente | 2026-12-15 |
| [Módulos A y B: transacciones y lotes](03-api/modulos-a-b.md) | Referencia API | Vigente | 2026-12-15 |
| [Módulo C: conciliación bancaria](03-api/modulo-c-conciliacion.md) | Referencia API | Vigente | 2026-12-15 |
| [Deudas](03-api/deudas.md) | Referencia API | Vigente | 2026-12-15 |
| [Ingresos fijos](03-api/ingresos-fijos.md) | Referencia API | Vigente | 2026-12-15 |
| [Cuentas y categorías](03-api/catalogos.md) | Referencia API | Vigente | 2026-12-15 |
| [Prompt inicial](04-especificaciones/01-prompt-inicial.md) | Especificación | Histórico | 2026-12-15 |
| [Orquestación y planeación](04-especificaciones/00-orquestacion.md) | Especificación | Histórico | 2026-12-15 |
| [Mejora de modelos y reglas de negocio](04-especificaciones/02-mejora-modelos.md) | Especificación | Implementado | 2026-12-15 |
| [Inicialización del microservicio](05-bitacoras/2026-06-22-inicializacion/resultado.md) | Bitácora | Histórico | 2026-12-15 |
| [Módulos A y B](05-bitacoras/2026-06-24-modulos-a-b/resultado.md) | Bitácora | Histórico | 2026-12-15 |
| [Modelos V2](05-bitacoras/2026-07-02-modelos-v2/resultado.md) | Bitácora | Histórico | 2026-12-15 |
| [MarkItDown y lógica de negocio](05-bitacoras/2026-07-markitdown/resultado.md) | Bitácora | Histórico | 2026-12-15 |
| [Pruebas: estandarización y fase 3](05-bitacoras/2026-12-16-pruebas-fase-3/resultado.md) | Bitácora | Histórico | 2026-12-16 |

## Tipos de documento

| Carpeta | Contenido |
|---|---|
| `00-contexto/` | Sistemas externos y acuerdos de ecosistema |
| `01-guia/` | Procedimientos operativos: instalar, configurar, migrar, probar |
| `02-arquitectura/` | Diseño, modelos y decisiones estructurales |
| `03-api/` | Contratos HTTP por módulo |
| `04-especificaciones/` | Prompts y especificaciones que originaron el código |
| `05-bitacoras/` | Plan y resultado de cada sesión de trabajo |
| `06-archivo/` | Documentos obsoletos que se conservan por trazabilidad |
| `assets/` | PDFs, capturas y diagramas usados como fixtures o referencia |

## Convenciones

1. **Nombres en `kebab-case.md`**. Las carpetas de bitácora usan fecha ISO
   (`AAAA-MM-DD`).
2. **Encabezado de estado** al inicio de cada documento:

   ```markdown
   > **Estado:** Vigente | Borrador | Obsoleto
   > **Última revisión:** AAAA-MM-DD
   > **Código relacionado:** `ruta/al/archivo.py`
   ```

3. **Enlaces relativos** únicamente. No usar rutas absolutas ni `file:///`.
4. **UTF-8 sin BOM**.
5. **Sin secretos**: las variables se documentan en
   [configuración](01-guia/configuracion.md) y `.env.example`.
6. **Una fuente de verdad por tema**: Swagger/OpenAPI para el contrato exacto;
   `app/db/migrations` para el esquema; `scripts_db` para las utilidades.
7. **Mantenimiento**: todo cambio de endpoint, modelo o variable de entorno debe
   actualizar el documento correspondiente en el mismo commit.
8. **Assets**: los archivos de ejemplo viven en `docs/assets/` y nunca se
   referencian desde la documentación con rutas absolutas.

## Cómo agregar documentación

- Guía nueva → `01-guia/`.
- Documento de diseño → `02-arquitectura/`.
- Endpoint nuevo → `03-api/` y actualizar el índice de esa carpeta.
- Decisión o especificación → `04-especificaciones/` con estado explícito.
- Sesión de trabajo → `05-bitacoras/AAAA-MM-DD-tema/{plan,resultado}.md`.
- Documento reemplazado → mover a `06-archivo/` y marcarlo como obsoleto.
