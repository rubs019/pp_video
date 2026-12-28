"""Étape 4 : enrichissement métadonnées + légendes bilingues via un LLM local Ollama.

Produit aussi les noms de fichiers enrichis, les .txt de légendes par clip et le manifeste global.
Ne lève jamais : en cas de panne LLM, on retombe sur un repli 'inconnu' non bloquant.
"""
import csv
import json
import os
import re
import unicodedata

import requests

from .config import (DOSSIER_SORTIE, LANGUES_LEGENDES, MANIFESTE_CSV, MANIFESTE_JSON,
                     MODELE_LLM, NOM_FICHIER_MAX, OLLAMA_NUM_CTX, OLLAMA_TIMEOUT,
                     OLLAMA_URL, PLATEFORMES, VALEUR_INCONNUE)


def _appeler_ollama(prompt, schema):
    """POST bas niveau vers Ollama. Renvoie la chaîne 'response'. Gère les modèles sans 'think'."""
    charge = {
        "model": MODELE_LLM,
        "prompt": prompt,
        "format": schema,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.1, "num_ctx": OLLAMA_NUM_CTX},
    }
    reponse = requests.post(OLLAMA_URL, json=charge, timeout=OLLAMA_TIMEOUT)
    if reponse.status_code == 400 and "think" in reponse.text.lower():
        charge.pop("think")  # modèle sans mode raisonnement : on réémet sans ce champ
        reponse = requests.post(OLLAMA_URL, json=charge, timeout=OLLAMA_TIMEOUT)
    reponse.raise_for_status()
    return reponse.json().get("response", "")


def _extraire_json(texte):
    """Extrait un objet JSON d'une sortie LLM (retire un bloc <think>, tolère du texte autour)."""
    texte = re.sub(r"<think>.*?</think>", "", texte, flags=re.DOTALL).strip()
    try:
        return json.loads(texte)
    except json.JSONDecodeError:
        debut, fin = texte.find("{"), texte.rfind("}")
        if debut != -1 and fin > debut:
            return json.loads(texte[debut:fin + 1])
        raise ValueError("Aucun JSON exploitable dans la réponse du LLM.")


_MOTS_VIDES_EVENEMENT = {
    "le", "la", "les", "de", "du", "des", "un", "une", "et", "en", "au", "aux", "sur",
    "the", "of", "and", "in", "at", "on", "vs", "fight", "night", "combat", "boxe",
    "boxing", "mma", "main", "event", "card", "live", "full", "resume", "highlights",
}
_ORGANISATIONS_CONNUES = {
    "ufc", "bellator", "pfl", "ksw", "ares", "glory", "dazn", "mvp",
    "bkfc", "pride", "strikeforce", "oktagon", "cage", "rizin",
}
_VALEURS_VIDES = {"", "inconnu", "inconnue", "unknown", "n/a", "na", "none", "null", "aucun", "aucune"}


def _normaliser_texte(texte):
    """Minuscules sans accents pour vérifier l'ancrage dans les métadonnées sources."""
    return unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode().lower()


def _texte_source(info, inclure_chaine=True):
    """Concatène et normalise les textes YouTube fournis (jamais upload_date)."""
    parties = [
        info.get("title", ""),
        info.get("description", ""),
        " ".join(info.get("tags") or []),
    ]
    if inclure_chaine:
        parties.extend([info.get("channel", ""), info.get("uploader", "")])
    return _normaliser_texte(" ".join(p for p in parties if p))


def _nettoyer_champ(valeur):
    """Nettoie un champ texte renvoyé par le LLM (ramène les faux 'unknown'/'N/A' à '')."""
    if not isinstance(valeur, str):
        return ""
    propre = valeur.strip()
    return "" if _normaliser_texte(propre) in _VALEURS_VIDES else propre


def _valider_date(valeur, texte_source=None):
    """N'accepte qu'une date AAAA-MM-JJ plausible et ancrée dans le texte source (jamais upload_date)."""
    if not isinstance(valeur, str):
        return None
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", valeur.strip())
    if not m:
        return None
    annee, mois, jour = map(int, m.groups())
    if not (1990 <= annee <= 2100 and 1 <= mois <= 12 and 1 <= jour <= 31):
        return None
    # Anti-hallucination : si un texte source est fourni, l'année doit réellement y figurer.
    if texte_source is not None and not re.search(rf"\b{annee}\b", texte_source):
        return None
    return valeur.strip()


def _valider_evenement(valeur, texte_source=None):
    """Valide l'événement contre le texte source pour bloquer les hallucinations (ex. 'UFC' inventé)."""
    propre = _nettoyer_champ(valeur)
    if not propre or texte_source is None:
        return propre
    tokens = re.findall(r"[a-z0-9]{2,}", _normaliser_texte(propre))
    if not tokens:
        return ""
    # Si une organisation connue est citée (ex. UFC, Bellator...), elle doit apparaître dans la source.
    orgs = [t for t in tokens if t in _ORGANISATIONS_CONNUES]
    if orgs and not any(re.search(rf"\b{re.escape(o)}\b", texte_source) for o in orgs):
        return ""
    significatifs = [t for t in tokens if t not in _MOTS_VIDES_EVENEMENT]
    cibles = significatifs or tokens
    if not any(re.search(rf"\b{re.escape(t)}\b", texte_source) for t in cibles):
        return ""
    return propre


def _schema_enrichissement():
    """Schéma JSON imposé à Ollama pour une sortie structurée fiable."""
    legende_std = {
        "type": "object",
        "properties": {"texte": {"type": "string"},
                       "hashtags": {"type": "array", "items": {"type": "string"}}},
        "required": ["texte", "hashtags"],
    }
    legende_yt = {
        "type": "object",
        "properties": {"titre": {"type": "string"}, "description": {"type": "string"},
                       "hashtags": {"type": "array", "items": {"type": "string"}}},
        "required": ["titre", "description", "hashtags"],
    }

    def bilingue(modele):
        return {"type": "object", "properties": {"fr": modele, "en": modele},
                "required": ["fr", "en"]}

    return {
        "type": "object",
        "properties": {
            "combattants": {"type": "array", "items": {"type": "string"}},
            "vainqueur": {"type": "string"},
            "perdant": {"type": "string"},
            "evenement": {"type": "string"},
            "date_combat": {"type": "string"},
            "categorie_poids": {"type": "string"},
            "methode": {"type": "string"},
            "resume": {"type": "string"},
            "legendes": {
                "type": "object",
                "properties": {
                    "instagram_reels": bilingue(legende_std),
                    "tiktok": bilingue(legende_std),
                    "youtube_shorts": bilingue(legende_yt),
                    "x": bilingue(legende_std),
                },
                "required": PLATEFORMES,
            },
        },
        "required": ["combattants", "vainqueur", "perdant", "evenement",
                     "date_combat", "categorie_poids", "methode", "legendes"],
    }


def _construire_prompt_enrichissement(info):
    """Construit le prompt d'extraction à partir des métadonnées YouTube (texte libre)."""
    titre = info.get("title", "")
    chaine = info.get("channel") or info.get("uploader") or ""
    description = (info.get("description") or "").strip()
    # On garde les 1 à 2 premiers paragraphes éditoriaux (le reste = liens/boilerplate promo).
    paragraphes = [p.strip() for p in re.split(r"\n\s*\n|Subscribe", description) if p.strip()]
    extrait = paragraphes[0] if paragraphes else ""
    if len(paragraphes) > 1 and len(extrait) < 120:
        extrait = f"{extrait}\n{paragraphes[1]}"
    tags = ", ".join((info.get("tags") or [])[:40])
    plateformes = ", ".join(PLATEFORMES)
    return (
        "Tu prépares des publications pour des clips de sports de combat (MMA, boxe, kickboxing). "
        "À partir des métadonnées YouTube ci-dessous, renvoie UNIQUEMENT un JSON conforme au schéma.\n\n"
        f"TITRE : {titre}\n"
        f"CHAÎNE : {chaine}\n"
        f"DESCRIPTION : {extrait}\n"
        f"TAGS : {tags}\n\n"
        "RÈGLES STRICTES ANTI-HALLUCINATION :\n"
        "- Extrais UNIQUEMENT les faits explicitement présents dans le TITRE, la CHAÎNE, la DESCRIPTION "
        "ou les TAGS ci-dessus. N'utilise JAMAIS ta mémoire générale et ne devine rien.\n"
        "- evenement : UNIQUEMENT si un nom d'événement ou d'organisation apparaît dans les métadonnées "
        "ci-dessus (ne mets JAMAIS 'UFC' si 'UFC' n'est pas écrit). Sinon renvoie \"\".\n"
        "- date_combat : UNIQUEMENT si une date complète (jour, mois, année) du combat est écrite dans "
        "le texte ci-dessus (format AAAA-MM-JJ) ; sinon renvoie \"\". Ne devine jamais le jour ou le mois "
        "et n'utilise jamais une date de mise en ligne.\n"
        "- categorie_poids, methode, vainqueur, perdant : renvoie \"\" si l'information n'est pas "
        "clairement indiquée dans le texte.\n"
        f"- Pour CHAQUE plateforme ({plateformes}), rédige une légende accrocheuse en FRANÇAIS (fr) "
        "ET en ANGLAIS (en), avec des hashtags adaptés au sport réel (boxe ou MMA selon le texte). "
        "YouTube Shorts = titre + description ; les autres = texte court."
    )


def _repli_metadonnees():
    """Métadonnées 'inconnu' quand l'enrichissement échoue : jamais bloquant."""
    return {
        "_enrichi": False, "combattants": [],
        "vainqueur": VALEUR_INCONNUE, "perdant": VALEUR_INCONNUE,
        "evenement": VALEUR_INCONNUE, "date_combat": None,
        "categorie_poids": VALEUR_INCONNUE, "methode": VALEUR_INCONNUE,
        "resume": "", "legendes": {},
    }


def enrichir_metadonnees(info):
    """Étape 4 : métadonnées + légendes via Ollama. NE LÈVE JAMAIS (repli propre sur panne)."""
    print("    Étape 4 : Enrichissement métadonnées (Ollama)...")
    try:
        brut = _appeler_ollama(_construire_prompt_enrichissement(info), _schema_enrichissement())
        meta = _extraire_json(brut)
    except Exception as e:
        print(f"    -> Enrichissement indisponible ({e}). Repli métadonnées 'inconnu'.")
        return _repli_metadonnees()
    texte_complet = _texte_source(info, inclure_chaine=True)
    texte_sans_chaine = _texte_source(info, inclure_chaine=False)
    meta["_enrichi"] = True
    meta["date_combat"] = _valider_date(meta.get("date_combat"), texte_sans_chaine)
    meta["evenement"] = _valider_evenement(meta.get("evenement"), texte_complet)
    for champ in ("vainqueur", "perdant", "categorie_poids", "methode"):
        meta[champ] = _nettoyer_champ(meta.get(champ))
    meta.setdefault("combattants", [])
    meta.setdefault("legendes", {})
    combattants = [c for c in (meta.get("combattants") or []) if isinstance(c, str) and c.strip()]
    a = meta.get("vainqueur") or (combattants[0] if len(combattants) >= 1 else "?")
    b = meta.get("perdant") or (combattants[1] if len(combattants) >= 2 else "?")
    print(f"    -> {a} vs {b} "
          f"@ {meta.get('evenement') or 'événement inconnu'} "
          f"({meta.get('date_combat') or 'date inconnue'})")
    return meta


def _slugifier(txt, longueur_max=NOM_FICHIER_MAX):
    """Translittère en ASCII, minuscules, tirets ; borne la longueur."""
    txt = unicodedata.normalize("NFKD", str(txt)).encode("ascii", "ignore").decode()
    txt = re.sub(r"[^\w\s-]", "", txt).strip().lower()
    txt = re.sub(r"[\s_-]+", "-", txt)
    return txt[:longueur_max].strip("-")


def _nom_de_famille(nom):
    """Dernier mot d'un nom complet (ex. 'Jorge Masvidal' -> 'Masvidal')."""
    nom = (nom or "").strip()
    return nom.split()[-1] if nom else ""


def construire_base_nom(meta, youtube_id):
    """Nom de base enrichi : AAAA-MM-JJ_evenement_vainqueur-vs-perdant_methode. Repli : id YouTube."""
    if not meta.get("_enrichi"):
        return youtube_id or "highlight"
    morceaux = []
    if meta.get("date_combat"):
        morceaux.append(meta["date_combat"])
    if meta.get("evenement") and meta["evenement"] != VALEUR_INCONNUE:
        morceaux.append(_slugifier(meta["evenement"], 20))
    vainqueur, perdant = _nom_de_famille(meta.get("vainqueur")), _nom_de_famille(meta.get("perdant"))
    if vainqueur and perdant:
        morceaux.append(f"{_slugifier(vainqueur, 20)}-vs-{_slugifier(perdant, 20)}")
    else:
        noms = [_nom_de_famille(c) for c in (meta.get("combattants") or [])[:2] if _nom_de_famille(c)]
        if len(noms) == 2:
            morceaux.append(f"{_slugifier(noms[0], 20)}-vs-{_slugifier(noms[1], 20)}")
    if meta.get("methode") and meta["methode"] != VALEUR_INCONNUE:
        morceaux.append(_slugifier(meta["methode"], 15))
    return "_".join(m for m in morceaux if m) or youtube_id or "highlight"


def ecrire_legende_video(base_nom, chemins_clips, meta):
    """Écrit UN .txt par vidéo ({base_nom}.txt) : liste des clips + légendes 4 plateformes × FR/EN.

    Les légendes sont au niveau vidéo (communes à tous les clips) : un seul fichier, pas de doublon.
    """
    chemin_txt = os.path.join(DOSSIER_SORTIE, f"{base_nom}.txt")
    legendes = meta.get("legendes") or {}
    combattants = [c for c in (meta.get("combattants") or []) if isinstance(c, str) and c.strip()]
    a = meta.get("vainqueur") or (combattants[0] if len(combattants) >= 1 else VALEUR_INCONNUE)
    b = meta.get("perdant") or (combattants[1] if len(combattants) >= 2 else VALEUR_INCONNUE)
    entete = (f"# {a} vs {b}"
              f" — {meta.get('evenement') or VALEUR_INCONNUE} "
              f"({meta.get('date_combat') or 'date inconnue'})")
    clips = ", ".join(os.path.basename(c) for c in chemins_clips) or "(aucun)"
    lignes = [entete, f"# Clips : {clips}", ""]

    if not meta.get("_enrichi") or not legendes:
        lignes.append("(Enrichissement indisponible — légendes non générées.)")
    else:
        titres = {"instagram_reels": "INSTAGRAM REELS", "tiktok": "TIKTOK",
                  "youtube_shorts": "YOUTUBE SHORTS", "x": "X (TWITTER)"}
        for plateforme in PLATEFORMES:
            bloc = legendes.get(plateforme) or {}
            lignes.append(f"===== {titres.get(plateforme, plateforme.upper())} =====")
            for langue in LANGUES_LEGENDES:
                contenu = bloc.get(langue) or {}
                lignes.append(f"[{langue.upper()}]")
                if "titre" in contenu:  # YouTube Shorts
                    lignes.append(f"Titre : {contenu.get('titre', '')}")
                    lignes.append(f"Description : {contenu.get('description', '')}")
                else:
                    lignes.append(contenu.get("texte", ""))
                hashtags = contenu.get("hashtags") or []
                if hashtags:
                    lignes.append(" ".join(h if h.startswith("#") else f"#{h}" for h in hashtags))
                lignes.append("")
    with open(chemin_txt, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes))
    return chemin_txt


def _lignes_manifeste(clips_chemins, meta, info, legende_txt):
    """Une ligne de manifeste par clip ; la légende est celle de la vidéo (commune aux clips)."""
    lignes = []
    for i, chemin in enumerate(clips_chemins):
        lignes.append({
            "chemin": chemin,
            "fichier": os.path.basename(chemin),
            "legende_txt": legende_txt,
            "video_id": info.get("id", ""),
            "url_source": info.get("webpage_url", ""),
            "combattants": ", ".join(meta.get("combattants") or []),
            "vainqueur": meta.get("vainqueur", VALEUR_INCONNUE),
            "perdant": meta.get("perdant", VALEUR_INCONNUE),
            "evenement": meta.get("evenement", VALEUR_INCONNUE),
            "date_combat": meta.get("date_combat") or "",
            "categorie_poids": meta.get("categorie_poids", VALEUR_INCONNUE),
            "methode": meta.get("methode", VALEUR_INCONNUE),
            "resume": meta.get("resume", ""),
            "enrichi": meta.get("_enrichi", False),
            "index_clip": i,
        })
    return lignes


def maj_manifeste(clips_chemins, meta, info, legende_txt):
    """JSON = source de vérité (upsert dédupliqué par 'chemin') ; CSV régénéré intégralement."""
    nouvelles_lignes = _lignes_manifeste(clips_chemins, meta, info, legende_txt)
    lignes = []
    if os.path.exists(MANIFESTE_JSON):
        try:
            with open(MANIFESTE_JSON, encoding="utf-8") as f:
                lignes = json.load(f)
        except (json.JSONDecodeError, OSError):
            lignes = []
    index = {l["chemin"]: l for l in lignes if isinstance(l, dict) and "chemin" in l}
    for ligne in nouvelles_lignes:
        index[ligne["chemin"]] = ligne  # upsert : pas de doublon par chemin
    lignes = list(index.values())
    with open(MANIFESTE_JSON, "w", encoding="utf-8") as f:
        json.dump(lignes, f, ensure_ascii=False, indent=2)
    if lignes:
        colonnes = []
        for ligne in lignes:
            for cle in ligne:
                if cle not in colonnes:
                    colonnes.append(cle)
        with open(MANIFESTE_CSV, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=colonnes, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(lignes)
    return len(lignes)
