# Aurelia Quant — Fondo de Inversión Autónomo Simulado (GitHub Pages + GitHub Actions)

Simulador completo de un **fondo de inversión cuantitativo autónomo** que opera con cotizaciones reales de bolsa y noticias financieras en tiempo real, partiendo de un **capital inicial de 1.000,00 €** y aplicando una **comisión fija de 1,00 € por cada operación** (compra o venta).

La arquitectura es **100% gratuita y sin servidor propio**:
- **Frontend estático (GitHub Pages)**: Dashboard financiero oscuro (`index.html`, `assets/styles.css`, `assets/app.js`) que lee directamente los archivos `data/*.json`.
- **Backend automatizado (GitHub Actions)**: Un workflow (`.github/workflows/trade.yml`) ejecuta el bot en Python (`bot/trader.py`) cada 30 minutos en horario de mercado (lunes a viernes), actualiza los precios y noticias, toma decisiones cuantitativas y hace `commit` y `push` automático de los JSON al repositorio.

---

## Estructura del Proyecto

```text
fondo-autonomo/
├── index.html                    # Dashboard web para GitHub Pages
├── assets/
│   ├── styles.css                # Diseño financiero oscuro moderno
│   └── app.js                    # Lógica del dashboard, gráfico Chart.js y filtros
├── data/
│   ├── portfolio.json            # Estado actual de cartera (inicializado con 1.000,00 €)
│   ├── history.json              # Evolución histórica e historial completo de operaciones
│   └── news.json                 # Últimos titulares económicos y sentimiento analizado
├── bot/
│   ├── config.json               # Activos, feeds RSS y reglas de riesgo configurables
│   ├── trader.py                 # Motor cuantitativo + análisis de noticias + gestión de riesgo
│   └── requirements.txt          # Dependencias Python del bot
├── tests/
│   └── test_trader.py            # Pruebas unitarias de reglas de efectivo, comisiones y riesgo
└── .github/
    └── workflows/
        └── trade.yml             # Automatización con cron cada 30 min + ejecución manual
```

---

## Guía Paso a Paso para Desplegarlo en GitHub (Gratis)

### Paso 1: Crear un repositorio público en GitHub y subir el proyecto

1. Entra en [github.com/new](https://github.com/new) y crea un **repositorio público** (por ejemplo, `fondo-autonomo`).
   - *Nota:* GitHub Pages es gratuito en repositorios públicos y GitHub Actions ofrece minutos ilimitados en repositorios públicos.
2. No marques la opción de añadir README ni `.gitignore` (este proyecto ya los incluye).
3. Desde tu terminal, dentro de la carpeta del proyecto, inicializa Git y sube los archivos:

```bash
git init
git add .
git commit -m "feat: inicializar fondo de inversión autónomo Aurelia Quant"
git branch -M main
git remote add origin https://github.com/TU_USUARIO/fondo-autonomo.git
git push -u origin main
```

---

### Paso 2: Habilitar permisos de escritura en GitHub Actions (MUY IMPORTANTE)

Para que el bot pueda guardar automáticamente los cambios en `data/portfolio.json`, `data/history.json` y `data/news.json`, debes dar permisos de lectura y escritura a GitHub Actions:

1. Ve a tu repositorio en GitHub y haz clic en **Settings** (Configuración).
2. En el menú izquierdo, entra en **Actions → General**.
3. Baja hasta la sección **Workflow permissions**.
4. Selecciona **Read and write permissions**.
5. Haz clic en **Save**.

---

### Paso 3: Activar GitHub Pages

1. En tu repositorio, ve a **Settings → Pages**.
2. En **Build and deployment → Source**, elige **Deploy from a branch**.
3. En **Branch**, selecciona `main` y la carpeta `/ (root)`.
4. Haz clic en **Save**.
5. En 1–2 minutos tu dashboard estará publicado en:
   `https://TU_USUARIO.github.io/fondo-autonomo/`

Gracias a que los archivos iniciales `data/*.json` ya vienen incluidos, la web funcionará desde el primer segundo mostrando los **1.000,00 €** iniciales.

---

### Paso 4: Probar la primera ejecución manual del bot

No hace falta esperar al siguiente ciclo del cron de 30 minutos:

1. Ve a la pestaña **Actions** de tu repositorio.
2. En la columna izquierda selecciona **Autonomous Trading Bot**.
3. Haz clic en **Run workflow → Run workflow**.
4. Cuando termine (tarda ~30 segundos), verás un nuevo commit automático `chore(bot): actualizar cartera y noticias (...)` y, tras unos segundos, pulsa **Recargar datos** en tu web de GitHub Pages para ver los precios, noticias y operaciones actualizadas.

---

## Cómo Funciona el Motor de Decisión (`bot/trader.py` y `bot/config.json`)

El bot evalúa cada activo configurado (`SPY`, `QQQ`, `AAPL`, `MSFT`, `NVDA`, `SAN.MC`, `ITX.MC`, `IBE.MC`, `ASML.AS`, `BTC-EUR`) convirtiendo automáticamente los activos en USD a EUR mediante el tipo de cambio `EURUSD=X`:

1. **Indicadores Cuantitativos**:
   - **Tendencia (35%)**: Posición del precio respecto a `SMA20` y `SMA50`, y cruce `SMA10 > SMA20`.
   - **RSI 14 (25%)**: Detecta sobreventa (oportunidad alcista) y sobrecompra (riesgo de corrección).
   - **Momentum 5 días (20%)**: Fuerza reciente del activo.
   - **Sentimiento de Noticias RSS (20%)**: Analiza titulares recientes de Yahoo Finance, MarketWatch, Investing.com ES y Expansión Mercados, asociando cada noticia a los activos relevantes.

2. **Reglas Estrictas de Gestión de Capital y Riesgo**:
   - **Comisión fija**: `1,00 €` deducido en cada compra y cada venta.
   - **Cero apalancamiento / nunca en descubierto**: Verifica siempre que `importe_orden + 1,00 € <= efectivo_disponible`.
   - **Orden mínima**: `50,00 €` (configurable en `bot/config.json`) para evitar que la comisión de 1 € erosione la rentabilidad.
   - **Diversificación máxima**: Máximo `25%` del valor total de la cartera en un solo activo y máximo `5` posiciones simultáneas.
   - **Stop-Loss automático**: Cierre si una posición cae `-6,0%`.
   - **Take-Profit automático**: Cierre si una posición alcanza `+12,0%`.
   - **Protección contra sobreoperación**: Máximo `2` operaciones por ejecución, tiempo mínimo de mantenimiento (`12 h`) antes de vender por señal técnica y enfriamiento (`24 h`) antes de recomprar un activo recién vendido.

Puedes ajustar cualquiera de estos parámetros editando `bot/config.json`.

---

## Pruebas y Uso Local

### Ejecutar el dashboard en local

```bash
python3 -m http.server 8000
```
Abre `http://localhost:8000` en tu navegador.

### Ejecutar el bot en modo simulación (`--dry-run`)

```bash
pip install -r bot/requirements.txt
python3 bot/trader.py --dry-run
```

### Ejecutar los tests unitarios

```bash
python3 -m unittest discover -s tests -v
```

---

## Aviso Legal

Este proyecto es un **simulador educativo** de inversión cuantitativa. No ejecuta órdenes reales con dinero real ni constituye asesoramiento financiero o recomendación de inversión.
