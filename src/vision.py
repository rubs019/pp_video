"""Étape 2 : validation visuelle via Qwen3-VL (MLX, Apache 2.0) et calcul du recadrage dynamique."""
import gc
import json
import os
import re

import cv2

from .config import (DOSSIER_BRUT, FRAMES_PAR_SEGMENT, INTERVALLE_SUIVI, LISSAGE_FENETRE,
                     MODELE_VISION, PAN_VITESSE_MAX, PROMPT_DETECTION, RATIO_VERTICAL,
                     RECADRAGE_DYNAMIQUE, SEUIL_PAN_FIT, VISION_LARGEUR_MAX)

# --- Modèle de vision chargé une seule fois (coûteux : ~5,5 Go en mémoire unifiée) ---
_modele_vision = None


def _charger_modele_vision():
    """Charge le VLM de vision (MLX) et le met en cache pour tout le run."""
    global _modele_vision
    if _modele_vision is None:
        try:
            from mlx_vlm import load
            from mlx_vlm.utils import load_config
        except ImportError as e:
            raise RuntimeError(
                "mlx-vlm est requis pour l'étape 2 : pip install mlx-vlm (Apple Silicon uniquement)."
            ) from e
        print(f"    Chargement de {MODELE_VISION} (une seule fois, patience)...")
        model, processor = load(MODELE_VISION)
        config = load_config(MODELE_VISION)
        _modele_vision = (model, processor, config)
    return _modele_vision


def _liberer_memoire_mlx():
    """Vide la mémoire unifiée Apple Silicon après inférence."""
    gc.collect()
    try:
        import mlx.core as mx
        mx.clear_cache()
    except Exception:
        pass


def _parser_boites(texte):
    """Extrait les boîtes [(x1, y1, x2, y2)] en coords 0-1000 depuis une sortie VLM (JSON bbox_2d)."""
    propre = re.sub(r"<think>.*?</think>", "", texte or "", flags=re.DOTALL)
    propre = re.sub(r"```(?:json)?|```", "", propre).strip()

    def _valider(coords):
        x1, y1, x2, y2 = [int(round(float(v))) for v in coords]
        x1, y1 = max(0, min(1000, x1)), max(0, min(1000, y1))
        x2, y2 = max(0, min(1000, x2)), max(0, min(1000, y2))
        return (x1, y1, x2, y2) if (x2 > x1 and y2 > y1) else None

    # 1. JSON natif Qwen3-VL : [{"bbox_2d": [x1, y1, x2, y2], "label": "..."}]
    debut, fin = propre.find("["), propre.rfind("]")
    if debut != -1 and fin >= debut:
        try:
            data = json.loads(propre[debut:fin + 1])
            if isinstance(data, list):
                boites = []
                for item in data:
                    if isinstance(item, dict) and isinstance(item.get("bbox_2d"), list) and len(item["bbox_2d"]) == 4:
                        b = _valider(item["bbox_2d"])
                        if b:
                            boites.append(b)
                return boites
        except (json.JSONDecodeError, ValueError, TypeError):
            pass

    # 2. Repli regex si JSON légèrement malformé (ex. crochet fermant oublié)
    boites = []
    for m in re.findall(r'"bbox_2d"\s*:\s*\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)', propre):
        b = _valider(m)
        if b:
            boites.append(b)
    if boites:
        return boites

    # 3. Compatibilité balises <box><x1><y1><x2><y2></box>
    for m in re.findall(r"<box><(\d+)><(\d+)><(\d+)><(\d+)></box>", propre):
        b = _valider(m)
        if b:
            boites.append(b)
    return boites


def _detecter_boites(model, processor, config, chemin_image):
    """Lance le grounding sur une image et renvoie les boîtes [(x1,y1,x2,y2)] en 0-1000."""
    from mlx_vlm import generate
    from mlx_vlm.prompt_utils import apply_chat_template

    prompt = apply_chat_template(processor, config, PROMPT_DETECTION, num_images=1)
    sortie = generate(
        model, processor, prompt, [chemin_image],
        max_tokens=160, temperature=0.0, verbose=False,
    )
    texte = getattr(sortie, "text", sortie)  # certaines versions renvoient un objet
    return _parser_boites(texte)


def _sauver_frame_vlm(frame, chemin):
    """Redimensionne la frame à VISION_LARGEUR_MAX avant écriture (accélère l'encodage VLM)."""
    h, w = frame.shape[:2]
    if VISION_LARGEUR_MAX and w > VISION_LARGEUR_MAX:
        echelle = VISION_LARGEUR_MAX / w
        frame = cv2.resize(frame, (VISION_LARGEUR_MAX, int(round(h * echelle))),
                           interpolation=cv2.INTER_AREA)
    cv2.imwrite(chemin, frame)


def _supprimer_fichiers(chemins):
    """Supprime silencieusement une liste de fichiers temporaires s'ils existent encore."""
    for chemin in chemins:
        if chemin and os.path.exists(chemin):
            try:
                os.remove(chemin)
            except OSError:
                pass


def _echantillonner_frames(video_path, debut, fin, n):
    """Extrait n frames réparties sur le segment. Renvoie (chemins_temp, largeur, hauteur)."""
    capture = cv2.VideoCapture(video_path)
    if not capture.isOpened():
        return [], 0, 0
    largeur = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    hauteur = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    chemins = []
    for k in range(n):
        instant = debut + (fin - debut) * (k + 1) / (n + 1)  # frames réparties dans le segment
        capture.set(cv2.CAP_PROP_POS_MSEC, instant * 1000)
        ok, frame = capture.read()
        if not ok:
            continue
        chemin = os.path.join(DOSSIER_BRUT, f"_frame_{int(instant)}_{k}.jpg")
        _sauver_frame_vlm(frame, chemin)
        chemins.append(chemin)
    capture.release()
    return chemins, largeur, hauteur


def _filtrer_combattants(boites, largeur, hauteur):
    """Isole les combattants : bande utile + plus grandes boîtes (au plus 2 combattants)."""
    if len(boites) <= 1:
        return list(boites)

    def aire(b):
        return (b[2] - b[0]) * (b[3] - b[1])

    aire_max = max(aire(b) for b in boites)
    # Qwen3-VL exclut déjà public/arbitre : bande large (5–95 %) et seuil d'aire souple (20 %)
    # pour conserver un combattant au sol ou plus éloigné de la caméra.
    centraux = [b for b in boites
                if 50 <= (b[0] + b[2]) / 2 <= 950 and aire(b) >= 0.20 * aire_max]
    candidats = centraux or boites
    return sorted(candidats, key=aire, reverse=True)[:2]  # au plus 2 combattants


def _percentile(valeurs, p):
    """Percentile linéaire (p dans 0..100) sur une liste non vide."""
    tri = sorted(valeurs)
    if len(tri) == 1:
        return tri[0]
    pos = (len(tri) - 1) * (p / 100.0)
    lo = int(pos)
    hi = min(len(tri) - 1, lo + 1)
    return tri[lo] + (tri[hi] - tri[lo]) * (pos - lo)


def _calculer_cadrage_depuis_span(cx, span, largeur, hauteur):
    """Spec de cadrage 9:16 depuis (cx, span) en pixels : crop serré si les combattants tiennent,
    sinon zoom arrière + fond flou (jamais de crop serré sur le vide entre deux combattants écartés)."""
    crop_w = int(round(hauteur * RATIO_VERTICAL)) // 2 * 2  # largeur paire (contrainte yuv420)
    besoin = span * 1.25  # envergure des combattants + 25 % de marge (bras/jambes non coupés)
    if besoin <= crop_w + 1:
        x = int(max(0, min(round(cx - crop_w / 2), largeur - crop_w))) // 2 * 2
        return {"mode": "crop", "x": x, "w": crop_w, "h": hauteur}
    # Écartés -> on élargit à leur envergure (bornée à la largeur source) + fond flou pour ramener en 9:16.
    src_w = int(min(largeur, max(crop_w, round(besoin)))) // 2 * 2
    x0 = int(max(0, min(round(cx - src_w / 2), largeur - src_w))) // 2 * 2
    return {"mode": "pad", "x": x0, "src_w": src_w, "h": hauteur, "cible_w": crop_w}


def _calculer_cadrage(boites, largeur, hauteur):
    """Spec de cadrage 9:16 pour un ensemble de boîtes (0-1000)."""
    cx, span = _centre_span(boites, largeur)
    return _calculer_cadrage_depuis_span(cx, span, largeur, hauteur)


def _echantillonner_trajectoire(video_path, debut, fin, n):
    """Comme _echantillonner_frames mais conserve l'instant : renvoie (points, largeur, hauteur)
    avec points = [(chemin_jpg, t_relatif)], t_relatif = instant - debut (0..durée)."""
    capture = cv2.VideoCapture(video_path)
    if not capture.isOpened():
        return [], 0, 0
    largeur = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    hauteur = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    points = []
    for k in range(n):
        instant = debut + (fin - debut) * (k + 1) / (n + 1)
        capture.set(cv2.CAP_PROP_POS_MSEC, instant * 1000)
        ok, frame = capture.read()
        if not ok:
            continue
        chemin = os.path.join(DOSSIER_BRUT, f"_traj_{int(instant)}_{k}.jpg")
        _sauver_frame_vlm(frame, chemin)
        points.append((chemin, instant - debut))
    capture.release()
    return points, largeur, hauteur


def _centre_span(boites, largeur):
    """(cx, span) en pixels : cx = milieu de l'envergure des combattants, span = largeur occupée."""
    xs1 = [b[0] / 1000 * largeur for b in boites]
    xs2 = [b[2] / 1000 * largeur for b in boites]
    minx, maxx = min(xs1), max(xs2)
    return (minx + maxx) / 2, (maxx - minx)


def _remplir_trous(vals):
    """Forward-fill puis back-fill des None (keyframes sans détection). None si tout est None."""
    if all(v is None for v in vals):
        return None
    out = list(vals)
    dernier = None
    for i, v in enumerate(out):
        if v is None:
            out[i] = dernier
        else:
            dernier = v
    suivant = None
    for i in range(len(out) - 1, -1, -1):  # comble les None de tête
        if out[i] is None:
            out[i] = suivant
        else:
            suivant = out[i]
    return out


def _lisser_trajectoire(t_list, cx_list, crop_w):
    """Moyenne glissante centrée (LISSAGE_FENETRE) puis limitation de vitesse de pano (anti à-coups)."""
    n = len(cx_list)
    demi = LISSAGE_FENETRE // 2
    liss = []
    for i in range(n):
        fenetre = cx_list[max(0, i - demi):min(n, i + demi + 1)]
        liss.append(sum(fenetre) / len(fenetre))
    v_max = PAN_VITESSE_MAX * crop_w  # px/s
    out = [liss[0]]
    for i in range(1, n):
        dmax = v_max * max(1e-3, t_list[i] - t_list[i - 1])
        delta = max(-dmax, min(liss[i] - out[-1], dmax))
        out.append(out[-1] + delta)
    return out


def _construire_expr_pan(t_list, x_list, x_max):
    """Expression ffmpeg x(t) : interpolation linéaire par morceaux, paliers aux extrémités,
    bornage dans [0, x_max] et offset pair (yuv420)."""
    expr = f"{x_list[-1]:.1f}"  # palier après la dernière keyframe
    for k in range(len(t_list) - 2, -1, -1):
        dt = t_list[k + 1] - t_list[k]
        pente = (x_list[k + 1] - x_list[k]) / dt if dt > 1e-6 else 0.0
        seg = f"{x_list[k]:.1f}+({pente:.4f})*(t-{t_list[k]:.3f})"
        expr = f"if(lt(t,{t_list[k + 1]:.3f}),{seg},{expr})"
    expr = f"if(lt(t,{t_list[0]:.3f}),{x_list[0]:.1f},{expr})"  # palier avant la 1re keyframe
    return f"2*floor(clip({expr},0,{x_max})/2)"  # bornage + offset pair


def _cadrage_statique(model, processor, config, video_path, debut, fin):
    """Cadrage figé : position médiane et envergure P75 sur les frames détectées."""
    points, largeur, hauteur = _echantillonner_trajectoire(video_path, debut, fin, FRAMES_PAR_SEGMENT)
    if not points:
        return None, "frames illisibles", None
    total, nb_max_combattants = 0, 0
    t_list, raw_boxes_list, filt_boxes_list = [], [], []
    cxs, spans = [], []
    try:
        for chemin, t_rel in points:
            boites = _detecter_boites(model, processor, config, chemin)
            total += len(boites)
            filtres = _filtrer_combattants(boites, largeur, hauteur)
            t_list.append(t_rel)
            raw_boxes_list.append(boites)
            filt_boxes_list.append(filtres)
            if filtres:
                cx, span = _centre_span(filtres, largeur)
                cxs.append(cx)
                spans.append(span)
                nb_max_combattants = max(nb_max_combattants, len(filtres))
    finally:
        _supprimer_fichiers([chemin for chemin, _ in points])
    if not cxs:
        return None, "aucune détection visuelle", None
    cadrage = _calculer_cadrage_depuis_span(_percentile(cxs, 50), _percentile(spans, 75), largeur, hauteur)
    debug = {
        "t_list": t_list,
        "raw_boxes": raw_boxes_list,
        "filtered_boxes": filt_boxes_list,
        "largeur": largeur,
        "hauteur": hauteur,
    }
    return cadrage, f"{total} détection(s), {nb_max_combattants} combattant(s), cadrage={cadrage['mode']}", debug


def _indices_prefiltre(total, nb_sondes):
    """Choisit nb_sondes indices régulièrement répartis dans [0, total-1] pour le pré-filtrage."""
    if total <= 0:
        return []
    k = max(1, min(nb_sondes, total))
    if k == total:
        return list(range(total))
    indices = []
    for j in range(k):
        idx = int(round((j + 1) * (total + 1) / (k + 1))) - 1
        idx = max(0, min(total - 1, idx))
        if idx not in indices:
            indices.append(idx)
    return indices


def _cadrage_pan(model, processor, config, video_path, debut, fin):
    """Panoramique fluide : pré-filtre rapide (FRAMES_PAR_SEGMENT frames), puis suivi complet.
    Renvoie (cadrage, info, debug) ou (None, raison, None).
    Utilise 'pan' (crop serré glissant) si les combattants tiennent, sinon 'pan_pad' (fenêtre élargie
    glissante + fond flou) pour ne jamais perdre les combattants quand ils sont écartés."""
    n = max(2, round((fin - debut) / INTERVALLE_SUIVI))
    points, largeur, hauteur = _echantillonner_trajectoire(video_path, debut, fin, n)
    if not points:
        return None, "frames illisibles", None
    crop_w = int(round(hauteur * RATIO_VERTICAL)) // 2 * 2

    t_list, cx_raw, spans = [], [], []
    raw_boxes_list, filt_boxes_list = [], []
    try:
        # Phase 1 : pré-filtre sur FRAMES_PAR_SEGMENT sondes pour rejeter vite les faux positifs
        # (walkouts, décisions, public) sans lancer les ~10 inférences VLM du suivi complet.
        sondes = _indices_prefiltre(len(points), FRAMES_PAR_SEGMENT)
        cache_boites = {}
        combat_detecte = False
        for idx in sondes:
            boites = _detecter_boites(model, processor, config, points[idx][0])
            cache_boites[idx] = boites
            if _filtrer_combattants(boites, largeur, hauteur):
                combat_detecte = True
        if not combat_detecte:
            return None, f"aucune détection visuelle (pré-filtre 0/{len(sondes)} frames)", None

        # Phase 2 : suivi complet en réutilisant les sondes déjà inférées (zéro doublon).
        for idx, (chemin, t_rel) in enumerate(points):
            boites = cache_boites[idx] if idx in cache_boites else _detecter_boites(model, processor, config, chemin)
            filtres = _filtrer_combattants(boites, largeur, hauteur)
            t_list.append(t_rel)
            raw_boxes_list.append(boites)
            filt_boxes_list.append(filtres)
            if filtres:
                cx, span = _centre_span(filtres, largeur)
                cx_raw.append(cx)
                spans.append(span)
            else:
                cx_raw.append(None)
                spans.append(None)
    finally:
        _supprimer_fichiers([chemin for chemin, _ in points])

    cxs_ok = [c for c in cx_raw if c is not None]
    spans_ok = [s for s in spans if s is not None]
    nb = len(spans_ok)
    if nb == 0:
        return None, "aucune détection visuelle", None

    debug = {
        "t_list": t_list,
        "raw_boxes": raw_boxes_list,
        "filtered_boxes": filt_boxes_list,
        "cx_raw": cx_raw,
        "largeur": largeur,
        "hauteur": hauteur,
    }

    if nb == 1:
        cadrage = _calculer_cadrage_depuis_span(cxs_ok[0], spans_ok[0], largeur, hauteur)
        return cadrage, f"1 keyframe détectée, cadrage={cadrage['mode']}", debug

    fit = sum(1 for s in spans_ok if s * 1.25 <= crop_w) / nb
    if fit >= SEUIL_PAN_FIT:
        x_max = max(0, largeur - crop_w)
        cx_liss = _lisser_trajectoire(t_list, _remplir_trous(cx_raw), crop_w)
        x_list = [int(max(0, min(round(c - crop_w / 2), x_max))) // 2 * 2 for c in cx_liss]
        expr = _construire_expr_pan(t_list, x_list, x_max)
        debug["cx_liss"] = cx_liss
        debug["x_list"] = x_list
        return {"mode": "pan", "w": crop_w, "h": hauteur, "expr": expr}, \
            f"{nb} keyframe(s) suivie(s), cadrage=pan", debug

    # Combattants écartés (fréquent en pied-poing / boxe) : fenêtre élargie P75 + suivi panoramique + fond flou.
    besoin_pan = _percentile(spans_ok, 75) * 1.25
    src_w = int(min(largeur, max(crop_w, round(besoin_pan)))) // 2 * 2
    x_max = max(0, largeur - src_w)
    if x_max < 8:
        # Envergure quasi pleine largeur 16:9 : aucun débattement pour paner -> pad pleine largeur.
        full_w = largeur // 2 * 2
        cadrage = {"mode": "pad", "x": 0, "src_w": full_w, "h": hauteur, "cible_w": crop_w}
        return cadrage, f"{nb} keyframe(s), pleine largeur ({full_w}px), cadrage=pad", debug

    cx_liss = _lisser_trajectoire(t_list, _remplir_trous(cx_raw), src_w)
    x_list = [int(max(0, min(round(c - src_w / 2), x_max))) // 2 * 2 for c in cx_liss]
    expr = _construire_expr_pan(t_list, x_list, x_max)
    debug["cx_liss"] = cx_liss
    debug["x_list"] = x_list
    return {"mode": "pan_pad", "src_w": src_w, "h": hauteur, "cible_w": crop_w, "expr": expr}, \
        f"{nb} keyframe(s) suivie(s) ({src_w}px), cadrage=pan_pad", debug


def verifier_et_cadrer_vision(video_path, candidats):
    mode = "panoramique" if RECADRAGE_DYNAMIQUE else "statique"
    nom_modele = MODELE_VISION.split("/")[-1]
    print(f"[{os.path.basename(video_path)}] Étape 2 : Validation visuelle ({nom_modele}, {mode})...")
    model, processor, config = _charger_modele_vision()
    clips_valides = []

    for debut, fin in candidats:
        if RECADRAGE_DYNAMIQUE:
            cadrage, info, debug = _cadrage_pan(model, processor, config, video_path, debut, fin)
        else:
            cadrage, info, debug = _cadrage_statique(model, processor, config, video_path, debut, fin)
        if cadrage is None:
            print(f"    Segment {debut}-{fin}s rejeté ({info}).")
            continue
        clips_valides.append({"debut": debut, "fin": fin, "cadrage": cadrage, "debug": debug})
        print(f"    Segment {debut}-{fin}s validé ({info}).")

    _liberer_memoire_mlx()
    print(f" -> {len(clips_valides)}/{len(candidats)} segment(s) validé(s) visuellement.")
    return clips_valides


# Alias de rétrocompatibilité
verifier_et_cadrer_locate_anything = verifier_et_cadrer_vision
