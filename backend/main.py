from contextlib import asynccontextmanager
import json
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import numpy as np
from pydantic import BaseModel, Field
import rasterio
from rasterio.warp import transform as warp_transform

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

RASTER_FILES = {
    "soc_atual": DATA_DIR / "sc_soc_atual_0_30cm.tif",
    "soc_potencial": DATA_DIR / "sc_soc_potencial_fn_0_30cm.tif",
    "carbon_gap": DATA_DIR / "sc_carbon_gap_fn_0_30cm.tif",
}
RESUMO_JSON = DATA_DIR / "resumo_sc.json"


class ConsultaPonto(BaseModel):
    lat: float = Field(..., ge=-35.0, le=5.0, description="Latitude em graus decimais (EPSG:4326)")
    lon: float = Field(..., ge=-75.0, le=-30.0, description="Longitude em graus decimais (EPSG:4326)")
    uso_atual: Literal["AGR", "PAST"] = Field(..., description="Uso atual do solo: AGR ou PAST")


def _amostrar_pixel(dataset: rasterio.DatasetReader, lon: float, lat: float) -> float | None:
    if dataset.crs is not None and str(dataset.crs) != "EPSG:4326":
        xs, ys = warp_transform("EPSG:4326", dataset.crs, [lon], [lat])
        x, y = xs[0], ys[0]
    else:
        x, y = lon, lat

    row, col = dataset.index(x, y)
    if row < 0 or col < 0 or row >= dataset.height or col >= dataset.width:
        return None

    val = next(dataset.sample([(x, y)]))[0]
    if val is None or np.isnan(val):
        return None
    if dataset.nodata is not None and np.isclose(float(val), float(dataset.nodata)):
        return None
    return float(val)


@asynccontextmanager
async def lifespan(app: FastAPI):
    datasets: dict[str, rasterio.DatasetReader] = {}
    for chave, caminho in RASTER_FILES.items():
        if caminho.exists():
            datasets[chave] = rasterio.open(caminho)
    app.state.datasets = datasets

    if RESUMO_JSON.exists():
        app.state.resumo = json.loads(RESUMO_JSON.read_text(encoding="utf-8"))
    else:
        app.state.resumo = {}

    try:
        yield
    finally:
        for ds in app.state.datasets.values():
            ds.close()


app = FastAPI(
    title="API Potencial de Carbono no Solo — SC (0–30 cm)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Depois você pode restringir ao domínio do GitHub Pages
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/")
def raiz():
    return {
        "status": "ok",
        "rasters_carregados": list(app.state.datasets.keys()),
        "resumo_carregado": bool(app.state.resumo),
    }


@app.post("/calcular")
def calcular(payload: ConsultaPonto):
    ds_atual = app.state.datasets.get("soc_atual")
    ds_pot = app.state.datasets.get("soc_potencial")
    ds_gap = app.state.datasets.get("carbon_gap")

    if not ds_atual or not ds_pot:
        raise HTTPException(status_code=500, detail="Arquivos raster obrigatórios não encontrados em backend/data/.")

    soc_atual = _amostrar_pixel(ds_atual, payload.lon, payload.lat)
    soc_pot = _amostrar_pixel(ds_pot, payload.lon, payload.lat)
    gap_raster = _amostrar_pixel(ds_gap, payload.lon, payload.lat) if ds_gap else None

    param_regional = app.state.resumo.get(
        payload.uso_atual,
        app.state.resumo.get("rasters", {}),
    )

    if soc_atual is None or soc_pot is None:
        return {
            "lat": payload.lat,
            "lon": payload.lon,
            "uso_atual": payload.uso_atual,
            "unidade": "Mg C ha⁻¹ (0–30 cm)",
            "status": "fora_area_ou_sem_dado",
            "alerta": "Ponto sem dado válido nos rasters de Santa Catarina. Utilize o parâmetro regionalizado como referência.",
            "estoque_referencia": None,
            "estoque_potencial": None,
            "gap_incorporacao": None,
            "parametro_regionalizado": param_regional,
        }

    gap = gap_raster if gap_raster is not None else (soc_pot - soc_atual)
    status = "ok"
    alerta = None

    if gap < 0:
        status = "gap_negativo_inconsistencia"
        alerta = (
            "Gap potencial negativo neste ponto: o estoque atual/referência supera ou iguala o potencial estimado "
            "(ex.: dinâmica local ou silvicultura). Compare com o parâmetro regionalizado."
        )

    return {
        "lat": payload.lat,
        "lon": payload.lon,
        "uso_atual": payload.uso_atual,
        "unidade": "Mg C ha⁻¹ (0–30 cm)",
        "status": status,
        "estoque_referencia": round(soc_atual, 2),
        "estoque_potencial": round(soc_pot, 2),
        "gap_incorporacao": round(gap, 2),
        "alerta": alerta,
        "parametro_regionalizado": param_regional,
    }