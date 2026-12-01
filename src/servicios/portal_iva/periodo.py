"""
Cálculo de los períodos fiscales a procesar en el Portal IVA.

Regla: hasta el día de corte (inclusive) el mes anterior todavía se está
cerrando, así que se procesan los dos períodos (anterior y en curso); a
partir del día siguiente, solo el mes en curso.

    hoy 01/12/2026 → [11/2026, 12/2026]
    hoy 10/12/2026 → [11/2026, 12/2026]
    hoy 11/12/2026 → [12/2026]
    hoy 05/01/2027 → [12/2026, 01/2027]   (cruza el año)

Siempre en orden cronológico: el anterior primero.
"""

import re
from datetime import date
from typing import List, Optional

DIA_CORTE_DEFAULT = 10

_FORMATO_PERIODO = re.compile(r"^(0[1-9]|1[0-2])/(\d{4})$")


def calcular_periodos(hoy: Optional[date] = None, dia_corte: int = DIA_CORTE_DEFAULT) -> List[str]:
    """Devuelve los períodos a procesar como 'MM/AAAA' (formato del combo del Portal IVA)."""
    hoy = hoy or date.today()
    actual = f"{hoy.month:02d}/{hoy.year}"
    if hoy.day > dia_corte:
        return [actual]
    anio, mes = (hoy.year - 1, 12) if hoy.month == 1 else (hoy.year, hoy.month - 1)
    return [f"{mes:02d}/{anio}", actual]


def validar_periodos(texto: str) -> List[str]:
    """
    Valida uno o más períodos forzados a mano ('MM/AAAA', separados por coma)
    y los devuelve en orden cronológico y sin repetidos.
    """
    periodos = []
    for p in (x.strip() for x in texto.split(",")):
        if not _FORMATO_PERIODO.match(p):
            raise ValueError(f"Período inválido '{p}': el formato esperado es MM/AAAA (ej: 11/2026)")
        if p not in periodos:
            periodos.append(p)
    return sorted(periodos, key=lambda p: (p[3:], p[:2]))


def compacto(periodo: str) -> str:
    """'11/2026' → '202611' (para nombres de archivo)."""
    return f"{periodo[3:]}{periodo[:2]}"
