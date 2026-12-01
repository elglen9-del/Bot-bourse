"""Score final sur 100 et verdict, à partir de toutes les dimensions.

Poids des familles (modifiables dans POIDS) :
  Technique 40 (critères propres à chaque stratégie, voir strategie.py) · Gain/risque 10 ·
  Historique 10 · Marché 10 · Fondamentaux 15 · News 15
"""
from __future__ import annotations

from fondamentaux import jours_jusqua

POIDS = {"Technique": 40, "Gain/risque": 10, "Historique": 10, "Marché": 10, "Fondamentaux": 15, "News": 15}
FAMILLES = {k: [k] for k in POIDS}
RESULTATS_PROCHES = 5      # jours : publication de résultats imminente = risque de gap
RESULTATS_BLOQUANTS = 2


def c01(x) -> float:
    if x is None or x != x:
        return 0.0
    return float(min(max(x, 0.0), 1.0))


def _marche(ctx: dict | None, rs: float | None) -> float:
    if not ctx:
        return 0.5
    regime = (0.6 if ctx["au_dessus_mm200"] else 0) + (0.4 if ctx["au_dessus_mm50"] else 0)
    force = 0.5 if rs is None else c01((rs + 0.05) / 0.25)
    return 0.5 * regime + 0.5 * force


def _fondamentaux(f: dict | None, cours: float) -> float:
    if not f:
        return 0.5
    # consensus des analystes (1 = achat fort, 5 = vente)
    if f["consensus"] is not None and (f["nb_analystes"] or 0) >= 3:
        cons = c01((3.2 - f["consensus"]) / 1.7)
    else:
        cons = 0.4
    pot = c01((f["objectif_analystes"] / cours - 1) / 0.25) if f["objectif_analystes"] else 0.4
    s = (f.get("sante") or {}).get("score")
    q = s / 100 if s is not None else 0.45
    return 0.25 * cons + 0.25 * pot + 0.5 * q      # la santé financière compte pour moitié


def _news(s: dict | None, f: dict | None) -> float:
    if not s:
        return 0.55
    if s["grave"]:
        return 0.0
    # Pas d'actualité négative pendant un repli = baisse plutôt « technique » → favorable
    base = 0.6 + 0.4 * s["sentiment"]
    j = jours_jusqua(f.get("prochains_resultats")) if f else None
    if j is not None and 0 <= j <= RESULTATS_PROCHES:
        base -= 0.3
    return c01(base)


def calculer(fiche: dict, ctx: dict | None, rs: float | None, fond: dict | None, synth: dict | None,
             edge: dict | None = None) -> None:
    """edge : statistiques de backtest de la stratégie sur le marché de l'action."""
    """Complète la fiche avec score, détail, verdict et alertes supplémentaires."""
    tp = fiche["technique_parts"]
    parts = {"Technique": sum(v * p for v, p in tp.values()) / max(sum(p for _, p in tp.values()), 1)}
    parts["Gain/risque"] = c01((fiche["rr"] or 0) / 2)
    h = fiche["historique"]
    parts["Historique"] = c01((h["taux_reussite"] - 0.4) / 0.3) if h["n"] >= 3 else 0.35
    parts["Marché"] = _marche(ctx, rs)
    parts["Fondamentaux"] = _fondamentaux(fond, fiche["cours"])
    parts["News"] = _news(synth, fond)

    detail = {k: round(parts[k] * POIDS[k], 1) for k in POIDS}
    fiche["detail_score"] = {
        fam: {"points": round(sum(detail[k] for k in ks)), "max": sum(POIDS[k] for k in ks)}
        for fam, ks in FAMILLES.items()
    }
    fiche["score"] = int(round(sum(detail.values())))
    fiche["force_relative"] = rs

    # ---- alertes complémentaires
    al = fiche["alertes"]
    j_res = jours_jusqua(fond.get("prochains_resultats")) if fond else None
    j_div = jours_jusqua(fond.get("ex_dividende")) if fond else None
    if synth and synth["grave"]:
        al.insert(0, f"Mauvaise nouvelle récente : « {synth['titre_grave']} »")
    if j_res is not None and 0 <= j_res <= RESULTATS_PROCHES:
        al.append(f"Résultats publiés dans {j_res} jour(s) : risque de forte variation")
    if j_div is not None and -5 <= j_div <= 0:
        al.append("Dividende détaché récemment : une partie de la baisse est mécanique")
    if ctx and ctx["regime"] == "baissier":
        al.append("Marché global en tendance baissière : les stratégies de momentum y sont plus risquées")
    if fond and fond.get("vad_flottant") and fond["vad_flottant"] > 0.15:
        al.append(f"Ventes à découvert élevées ({fond['vad_flottant']*100:.0f} % du flottant)")
    note = ((fond or {}).get("sante") or {}).get("note")
    if note in ("D", "E"):
        al.append(f"Santé financière fragile (note {note}) : " + ", ".join(fond["sante"]["faibles"][:2] or ["voir le détail"]))
    if fond and fond.get("objectif_analystes") and fond["objectif_analystes"] < fiche["cours"]:
        al.append("Cours déjà au-dessus de l'objectif moyen des analystes")

    perdante = bool(edge and edge.get("n", 0) >= 30 and (edge.get("rendement_moyen") or 0) <= 0)
    non_validee = bool(edge and edge.get("validee") is False)
    fiche["strategie_perdante"] = perdante
    fiche["strategie_validee"] = None if not edge or "validee" not in edge else bool(edge["validee"])
    if perdante and fiche["statut"] != "aucun":
        al.insert(0, f"Stratégie non rentable sur ce marché : {edge['rendement_moyen'] * 100:+.2f} % par trade "
                     f"en moyenne après frais ({edge.get('source', 'backtest')}, {edge['n']} trades). Signal à prendre avec prudence.")
    elif non_validee and fiche["statut"] != "aucun" and edge.get("mensuelle"):
        al.insert(0, "Stratégie pas encore testée sur ce marché (trop peu d'actions suivies)." if not edge.get("n") else
                     "Stratégie non validée sur ce marché : sur 2011-2018 ou sur 2019-2026, elle n'a pas fait mieux que "
                     "garder toutes les actions du marché à parts égales (ni en rendement, ni en pire baisse, à risque comparable).")
    elif non_validee and fiche["statut"] != "aucun":
        al.insert(0, "Stratégie non validée sur ce marché : elle n'a pas gagné au moins 0,10 % par trade à la fois sur 2011-2018 et sur 2019-2026.")

    # ---- verdict
    if synth and synth["grave"]:
        v, code = "Éviter : baisse liée à une mauvaise nouvelle", "eviter"
    elif j_res is not None and 0 <= j_res <= RESULTATS_BLOQUANTS:
        v, code = "Attendre la publication des résultats", "attendre"
    elif fiche["statut"] == "confirme" and (perdante or non_validee):
        v, code = "À surveiller (stratégie non validée sur ce marché)", "surveiller"
    elif fiche["statut"] == "confirme" and fiche["score"] >= 65:
        v, code = "Opportunité forte", "forte"
    elif fiche["statut"] == "confirme":
        v, code = "Opportunité", "opportunite"
    elif fiche["statut"] == "formation":
        detail = {"momentum": "pourrait entrer dans la liste à la fin du mois",
                  "plus_haut": "pourrait entrer dans la liste à la fin du mois",
                  "momentum_court": "pourrait entrer dans la liste à la fin du mois",
                  "rebond": "retournement pas encore confirmé", "cassure": "proche de son plus haut",
                  "pullback": "reprise pas encore confirmée", "rsi2": "repli pas encore assez marqué",
                  "gap": "bond récent, le point d'entrée idéal est passé"}.get(fiche.get("strategie"), "signal en formation")
        v, code = f"À surveiller ({detail})", "surveiller"
    else:
        v, code = "Pas de signal pour l'instant", "neutre"
    fiche["verdict"], fiche["verdict_code"] = v, code
