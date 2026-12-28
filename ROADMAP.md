# Roadmap & Backlog — Machine à highlights MMA

Suivi des améliorations identifiées pour la suite du projet.

## Priorité haute (qualité des clips)

- [ ] **Corriger le cadrage 9:16 (combattants hors champ ou tronqués)**
  - **Symptôme** : sur plusieurs clips, les combattants sont absents du cadre (seul l'arbitre ou le vide entre eux apparaît) ou coupés sur les bords.
  - **Causes identifiées dans `src/vision.py` et `src/decoupage.py`** :
    1. Dans `_calculer_cadrage`, quand l'envergure des deux combattants dépasse `plafond = 2.2 * crop_w` (~889 px en 720p), le code bascule en `crop` serré de 404 px centré sur leur milieu → filme le vide/l'arbitre entre les deux.
    2. En mode `RECADRAGE_DYNAMIQUE=True`, `_cadrage_pan` abandonne le suivi dès que `fit < SEUIL_PAN_FIT` (0,5) — très fréquent en boxe/MMA debout où deux combattants dépassent 404 px — et retombe sur un cadrage **statique** figé sur une seule frame (`meilleur`) pour les 30 secondes.
    3. Le mode `pad` (zoom arrière + fond flou) n'est pas dynamique : la fenêtre `src_w` reste figée à un `x` fixe même quand l'action traverse la cage/le ring.
  - **Pistes de solution** :
    - Ne jamais basculer `besoin > plafond` vers un `crop` serré sur le vide : privilégier `pad` (largeur plafonnée à la largeur vidéo) ou recadrer sur le combattant le plus actif / central.
    - Supporter un **panoramique élargi (`pan_pad`)** : suivre `cx(t)` avec une largeur de fenêtre adaptée à l'envergure médiane du segment + fond flou, au lieu de figer en statique quand `fit < 0.5`.
    - Utiliser la position médiane (ou suivi continu) plutôt qu'une unique frame `meilleur` en cas de repli statique.

## Étape 1 — Détection audio

- [ ] **Repli audio adaptatif automatique**
  - Garder un seuil strict (`PERCENTILE_PIC = 98`) en première passe sur les combats complets, et relancer automatiquement avec un seuil plus souple (`93`) uniquement si l'étape 2 valide 0 clip (cas des résumés avec musiques d'entrée / walkouts très forts).
- [ ] **Aligner la documentation sur `PERCENTILE_PIC`**
  - Mettre à jour `README.md`, `README.fr.md` et `docs/` pour refléter le réglage courant (ou le mécanisme de repli à deux niveaux).

## Robustesse & tests

- [ ] **Suite de tests unitaires (`pytest`)**
  - Couvrir les fonctions pures sans GPU : `_parser_boites`, `_filtrer_combattants`, `_calculer_cadrage`, `_lisser_trajectoire`, `_construire_expr_pan` (`src/vision.py`), validation et anti-hallucination des métadonnées (`src/enrichissement.py`), et détection de pics sur signal synthétique (`src/audio.py`).

## Évolutions produit

- [ ] **Sous-titres dynamiques 100 % locaux (`mlx-whisper`)**
  - Transcrire les commentaires sur les 30 s du clip et incruster des sous-titres synchronisés pour améliorer la rétention (Reels / TikTok / Shorts).
- [ ] **Validation & retouche légère dans `interface_web.py`**
  - Permettre dans Streamlit d'ajuster `debut`/`fin`, corriger les métadonnées ou écarter un clip avant export.
- [ ] **Publication / programmation automatisée**
  - Brancher `highlights_prets/manifeste.json` vers une API de publication ou de scheduling (YouTube Shorts API, Buffer, Metricool, etc.).
