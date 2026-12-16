# Memorando de arquitectura y diseño: PersonalFinances

> **Estado:** Histórico
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/`, `docs/02-arquitectura/`

> Este documento recoge la planeación original del microservicio. El código
> evolucionó; para el estado actual ver [Visión general](../02-arquitectura/vision-general.md).

Este documento consolida la visión de producto, las decisiones tecnológicas y la estrategia de implementación acordadas para el nuevo microservicio de **Finanzas Personales (PersonalFinances)**, diseñado para integrarse de forma nativa y políglota al ecosistema de **Punto Kontable**.

---

## 1. Alineación con la Arquitectura Base

El microservicio se acoplará estrictamente a las reglas preestablecidas en [sistema-punto-kontable.md](../00-contexto/sistema-punto-kontable.md). Aunque se desarrollará en un stack tecnológico diferente (Python), respetará el diseño gobernado por el **API Gateway** en **ASP.NET Core 9.0**:

*   **Autenticación Centralizada:** El microservicio no gestionará registros ni logins. Delegará la verificación en el Gateway y consumirá el JWT Bearer Token entrante.
*   **Aislamiento Multi-Tenant:** Se extraerá el claim `tenantId` del token para aplicar filtros de consulta globales en la base de datos SQLite compartida, garantizando que los datos financieros estén aislados lógicamente por usuario/empresa.
*   **Reglas de Integridad:** Se prohíbe el borrado físico de transacciones o cuentas; se aplicará *Soft Delete* (`is_active = False`). Además, las relaciones de base de datos usarán borrado restrictivo (`Restrict`).
*   **Abstracción de Datos:** Ninguna entidad de base de datos se expondrá directamente en las respuestas HTTP; se emplearán esquemas de validación estrictos (DTOs) para todas las requests y responses.
*   **Enrutamiento:** El tráfico será redirigido de forma transparente por el reverse proxy YARP del Gateway bajo el prefijo de ruta correspondiente.

---

## 2. Definición Funcional (Propuesta de Valor e Ideas de Producto)

Para resolver la fricción del registro manual de gastos (causa principal del abandono de este tipo de aplicaciones), el microservicio implementará cuatro pilares funcionales:

### A. Canal de Entrada Híbrido (Manual / Inteligente)
El sistema permitirá dos vías de registro agnósticas:
1.  **Tradicional:** Formulario manual estándar en Angular que se consolida de inmediato en la base de datos en estado `Confirmed`.
2.  **Smart Ingestion (IA):** Carga de imágenes (capturas de pantalla de Nequi, aplicaciones bancarias, fotos de recibos) o PDFs (facturas electrónicas). Un modelo de lenguaje de visión (OpenAI o modelo local vía Ollama) procesará el archivo y extraerá un JSON estructurado con: *Monto, Fecha, Comercio y Categoría sugerida*. Estos registros se guardarán en una tabla temporal en estado `PendingReview` para que el usuario los valide con un solo clic.

### B. Procesamiento por Lotes (Bulk Processing)
Para optimizar el tiempo del usuario al digitalizar múltiples recibos acumulados:
*   Se permitirá la carga masiva simultánea de **hasta un máximo de 10 archivos** por petición.
*   El backend procesará estos documentos de manera asíncrona en segundo plano para evitar congelar la interfaz, notificando al frontend Angular cuando el lote esté listo para revisión en un panel unificado.

### C. Motor de Conciliación Bancaria (El "Cruce" de Datos)
Herramienta diseñada para contrastar la "verdad absoluta" de las cuentas bancarias con los registros de la app:
*   El usuario subirá el extracto mensual en PDF o CSV (ej. Nequi o bancos tradicionales).
*   El backend mapeará los movimientos reales y ejecutará un algoritmo de emparejamiento basado en tres variables: **Monto exacto, ventana de tiempo cercana (±3 días) y similitud de texto**.
*   Clasificará los resultados en un panel interactivo: `Conciliado` (Coincidencia exitosa), `Sugerido` (Posible coincidencia que requiere aprobación manual) y `No Encontrado` (Gastos fantasma del extracto que el usuario olvidó registrar).

### D. Ventana de Análisis Inteligente (Insights)
En lugar de mostrar únicamente gráficos estadísticos planos, el sistema generará analíticas descriptivas y proactivas procesadas en lenguaje humano:
*   **Alertas de Ritmo:** Notificaciones si una tarjeta de crédito o cuenta está teniendo una velocidad de gasto (frecuencia/monto) inusualmente alta respecto al promedio del mes.
*   **Identificación de "Gastos Hormiga":** Alertas sobre el gasto recurrente más repetido del mes (ej. "Has comprado 14 veces en Uber este mes, sumando $X").
*   **Refuerzo Positivo:** Felicitaciones automatizadas cuando una categoría se mantenga significativamente por debajo del presupuesto planeado.

---

## 3. Justificación de la Arquitectura Políglota (El "Cómo")

Se determinó que la combinación de **Python (Backend)** y **Angular (Frontend)** es la ideal por las siguientes razones de ingeniería:

*   **FastAPI sobre .NET para este Microservicio:** Python posee el monopolio y la madurez de las herramientas de ciencia de datos, manipulación de archivos y SDKs de Inteligencia Artificial (OpenAI, LangChain, Pandas). FastAPI ofrece un rendimiento asíncrono excepcional para gestionar las llamadas de los modelos de IA sin bloquear los hilos del servidor, manteniendo una estructura de controladores, inyección de dependencias y documentación Swagger automática idéntica a la experiencia de ASP.NET Core 9.0.
*   **Visualización Eficiente de Gráficos (JSON vs Imágenes/PowerBI):** 
    *   *Descarte de Matplotlib:* Genera imágenes estáticas no interactivas, rompiendo la experiencia de usuario moderna.
    *   *Descarte de PowerBI:* Introduce costos elevados de licenciamiento (PowerBI Embedded) y dependencias pesadas en el frontend.
    *   *Estrategia Elegida:* El microservicio en Python utilizará **Pandas** exclusivamente como motor de cálculo para procesar datos duros y consumirá poca memoria. Retornará estructuras JSON limpias. El frontend en **Angular** recibirá estos objetos JSON y renderizará gráficos vectoriales e interactivos de forma nativa utilizando librerías modernas como **ApexCharts** o **Chart.js**.

---

## 4. Prompt de orquestación

El prompt técnico unificado se conserva en [Prompt inicial](01-prompt-inicial.md). Se eliminó de este documento para evitar duplicación.
