# Roadmap & Backlog — Machine à highlights MMA

Suivi des améliorations et de la feuille de route **B2C v2** (YouTube Shorts, Instagram Reels, X, Snapchat Spotlight).

## Déjà livré (v1.x)

- [x] **Corriger le cadrage 9:16 (`pan_pad`)** : suppression du crop serré sur le vide entre deux combattants écartés, ajout du panoramique élargi avec fond flou (`pan_pad`), support `--debug-video` et vitesse de suivi ajustée.
- [x] **Bloquer les hallucinations de métadonnées (étape 4)** : prompt anti-hallucination avec chaîne YouTube + validation déterministe ancrée dans le texte source (`src/enrichissement.py`).
- [x] **Accélérer le mode panoramique (étape 2)** : pré-filtrage rapide sur 2 frames avant le suivi complet (`src/vision.py`).

---

## Cap produit B2C v2 — Format « Micro-analyse Fight IQ » (15–30 s)

Objectif : passer du re-cut brut à un format éditorial **transformatif** (meilleure rétention, double diffusion FR + EN, réduction des risques Content ID / « contenu réutilisé »).

- [ ] **Architecture hybride Qwen3-VL + Pose (squelette)**
  - Conserver Qwen3-VL en pré-filtre sémantique (2 frames : combat actif vs walkout/décision).
  - Relayer le suivi à un modèle Pose (15–30 FPS) sur les segments validés :
    - cadrage fluide image par image centré sur les **têtes + torses** ;
    - détection visuelle de l'instant exact de l'impact / knockdown (accélération poignet/cheville, chute de tête) ;
    - incrustation signature **squelette stylisé / trajectoire** sur 1–2 s au ralenti avant l'impact.
  - *Note licence* : YOLO-Pose (Ultralytics, AGPL-3.0) utilisable en interne pour générer ses propres vidéos ; basculer sur **RTMPose (Apache 2.0)** en cas de distribution logicielle / SaaS.
- [ ] **Script court + voix-off 100 % locale (FR & EN)**
  - Générer un script d'analyse de 40–55 mots (FR + EN) lors de l'appel Ollama existant (`src/enrichissement.py`).
  - Synthétiser la voix-off en local sur Apple Silicon (ex. Kokoro-82M) avec *audio ducking* automatique sur la piste originale (permet aussi d'alimenter 2 chaînes FR et EN depuis la même vidéo source).
- [ ] **Sous-titres dynamiques mot-à-mot (`mlx-whisper` + `.ass` FFmpeg)**
  - Transcrire / aligner précisément la voix-off (ou les commentaires) et incruster des sous-titres haute rétention centrés.
- [ ] **Template de montage B2C 9:16 (`src/decoupage.py`)**
  - Bandeau **hook** (0–3 s) + séquence **ralenti 0,3× / freeze-frame Pose** autour de l'impact + reprise vitesse réelle, export propre sans watermark prêt pour YouTube Shorts, Reels, X et Snap Spotlight.

---

## Qualité pipeline & robustesse

- [ ] **Repli audio adaptatif automatique (`src/audio.py` / `src/pipeline.py`)**
  - Garder un seuil strict (`PERCENTILE_PIC = 98`) en première passe sur les combats complets, et relancer automatiquement avec un seuil plus souple (`93`) uniquement si l'étape 2 valide 0 clip (cas des résumés avec musiques d'entrée / walkouts très forts).
- [ ] **Aligner la documentation (`README.md`, `README.fr.md`, `docs/`)**
  - Mettre à jour les docs sur `PERCENTILE_PIC`, le pré-filtre panoramique et le nouveau mode `pan_pad`.
- [ ] **Suite de tests unitaires (`pytest`)**
  - Couvrir les fonctions pures sans GPU : `_parser_boites`, `_filtrer_combattants`, `_calculer_cadrage`, `_indices_prefiltre`, `_lisser_trajectoire`, `_construire_expr_pan` (`src/vision.py`), validation et anti-hallucination (`src/enrichissement.py`), et détection de pics sur signal synthétique (`src/audio.py`).

---

## Workflow & distribution

- [ ] **Validation & retouche légère dans `interface_web.py`**
  - Permettre dans Streamlit d'ajuster `debut`/`fin`, corriger les métadonnées/script ou écarter un clip avant export.
- [ ] **Publication / programmation automatisée multi-plateformes**
  - Brancher `highlights_prets/manifeste.json` vers une API de publication ou de scheduling (YouTube Shorts API, Buffer, Metricool, X, etc.).
- [ ] **Compilations longues YouTube (5–8 min)**
  - Assembler automatiquement plusieurs micro-analyses en une vidéo longue thématique pour capter un RPM YouTube bien supérieur aux Shorts.
