import json
from pathlib import Path
import numpy as np
import rasterio

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

RASTERS = {
    "soc_atual": DATA_DIR / "sc_soc_atual_0_30cm.tif",
    "soc_potencial": DATA_DIR / "sc_soc_potencial_fn_0_30cm.tif",
    "carbon_gap": DATA_DIR / "sc_carbon_gap_fn_0_30cm.tif",
}

SAIDA_JSON = DATA_DIR / "resumo_sc.json"


def analisar_raster(caminho: Path) -> dict:
    with rasterio.open(caminho) as src:
        crs_str = str(src.crs) if src.crs else "DESCONHECIDO"
        nodata_val = src.nodata
        arr = src.read(1, masked=True).compressed().astype(np.float64)
        arr = arr[np.isfinite(arr)]

        print(f"[{caminho.name}] CRS: {crs_str} | nodata: {nodata_val} | pixels válidos: {arr.size}")

        if arr.size == 0:
            return {
                "crs": crs_str,
                "n_pixels": 0,
                "media": None,
                "mediana": None,
                "p25": None,
                "p75": None,
            }

        return {
            "crs": crs_str,
            "n_pixels": int(arr.size),
            "media": round(float(np.mean(arr)), 2),
            "mediana": round(float(np.median(arr)), 2),
            "p25": round(float(np.percentile(arr, 25)), 2),
            "p75": round(float(np.percentile(arr, 75)), 2),
        }


def main():
    resumo_rasters = {}
    for chave, arq in RASTERS.items():
        if not arq.exists():
            print(f"AVISO: arquivo não encontrado -> {arq}")
            continue
        resumo_rasters[chave] = analisar_raster(arq)

    pot_ref = resumo_rasters.get("soc_potencial", {}).get("media")
    if pot_ref is None:
        pot_ref = 86.77

    # Referências iniciais para AGR e PAST (ajuste com os valores exatos do seu estudo se preferir)
    ref_agr = 63.50
    ref_past = 62.56

    payload = {
        "escopo": "Santa Catarina (0–30 cm, Mg C ha⁻¹)",
        "rasters": resumo_rasters,
        "AGR": {
            "escopo": "Santa Catarina — Agricultura (AGR)",
            "estoque_referencia": ref_agr,
            "estoque_potencial": pot_ref,
            "gap_regional": round(pot_ref - ref_agr, 2),
        },
        "PAST": {
            "escopo": "Santa Catarina — Pastagem (PAST)",
            "estoque_referencia": ref_past,
            "estoque_potencial": pot_ref,
            "gap_regional": round(pot_ref - ref_past, 2),
        },
    }

    SAIDA_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSalvo com sucesso em: {SAIDA_JSON}")


if __name__ == "__main__":
    main()