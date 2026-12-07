# dechop

Maakt een schokkerige Seedance-render weer vloeiend, zonder hem te hertimen. Haalt ook de freezes weg die sommige videomodellen zelf maken (`defreeze.py`).

*English: see [README.md](README.md).*

## Het probleem

Heeft een Seedance-job een video als input (video edit, referentie-naar-video), dan komt de render terug met minder frames dan de bron: **24 × d − 7** frames voor een job van d seconden, terwijl een bron op 25 fps er 25 × d heeft. Een bron van 100 frames komt terug als 89, 125 als 113, 200 als 185.

Seedance vertraagt daarvoor niet gelijkmatig. Het toont de bronframes één op één en **slaat er op vaste plaatsen één over**. Elke overgeslagen frame is een sprongetje, en de render voelt schokkerig.

De hele clip hertimen (RIFE of `minterpolate` naar N frames, Optical Flow, Speed Warp, een fps-conversie) lost dat niet op: een gelijkmatige retime houdt de ongelijke stappen en rekent elk frame opnieuw uit.

## Wat dechop doet

1. Per renderframe zoekt het uit waar dat in de bron hoort, op twee manieren: door de render met de bron te vergelijken, en uit de beweging in de render zelf.
2. Frames die goed staan blijven ongemoeid. Alleen de overgeslagen frames worden bijgerekend met **RIFE**.
3. Beide metingen worden geprobeerd; de versie die het gelijkmatigst loopt blijft.
4. Je krijgt een clip met evenveel frames en dezelfde fps als de bron, frame voor frame in sync: een `.mov` in ProRes 422 HQ voor de montage, en op vraag een H.264-kijkkopie.

Lijkt geen meting betrouwbaar, dan schrijft het niets.

## Freezes: defreeze

Een andere hapering komt van sommige modellen zelf (gezien bij HappyWan-renders): om de 4 frames gaat de beweging stap, stap, dubbele stap, **stilstand**. Het frame vóór de stilstand loopt één frame voor en wordt daarna herhaald. Hier ontbreekt niets, dus dechop laat het liggen en meldt `om de 4 frames een dubbele stap`.

`defreeze.py` herstelt dat patroon. Het vervangt alleen het vooruitgelopen frame door het midden tussen zijn buren (RIFE); het herhaalde frame blijft staan. Aantal frames en fps veranderen niet, en alle andere frames blijven onaangeroerd. Het heeft alleen de render nodig.

Op de render waarop het getest is (205 frames, 50 stilstanden) ging de `spreiding` van 1,63 naar 0,18 en gingen de zichtbare sprongen van 85 naar 2, terwijl 155 frames precies bleven zoals ze waren. Dat is voorlopig één render: kijk je eigen resultaat dus na.

## Installeren

Je hebt Windows met een NVIDIA-GPU nodig, en:

- **ffmpeg en ffprobe** op het pad.
- **Python met OpenCV en numpy** voor het meten: `pip install opencv-python numpy` (of miniconda).
- **ComfyUI portable**, een recente versie (getest met v0.34.2). dechop gebruikt er de RIFE-code en de GPU-torch van.
- **Het RIFE-model** `rife_v4.26_heavy.safetensors` in `ComfyUI\models\frame_interpolation\`, van [Comfy-Org/frame_interpolation](https://huggingface.co/Comfy-Org/frame_interpolation) op Hugging Face.
- De omgevingsvariabele **`DECHOP_COMFY`** op de map van je ComfyUI portable (de map met `python_embeded` en `ComfyUI` erin). Je kan die ook bovenaan `dechop.cmd` invullen.

### Als Claude Code-skill

Zet deze map in je skillsmap, zodat `SKILL.md` in `%USERPROFILE%\.claude\skills\dechop\` staat:

```
git clone https://github.com/guzzoai/dechop "%USERPROFILE%\.claude\skills\dechop"
```

Of download [`dechop.zip`](https://github.com/guzzoai/dechop/releases/latest/download/dechop.zip) en pak het uit in `%USERPROFILE%\.claude\skills\`. Vraag Claude daarna bijvoorbeeld *"deze render is schokkerig, dechop hem"* en geef de bronclip en de render.

### Zonder Claude

Sleep de bronclip en de render samen op `dechop.cmd`. De volgorde maakt niet uit. De herstelde clip (`<render>_dechop.mov`) en een kijkkopie komen naast de render.

Of vanuit een terminal:

```
python dechop.py BRON RENDER                         alleen meten
python dechop.py BRON RENDER --herstel --preview     herstellen, clip komt naast de render
python dechop.py BRON RENDER -o UIT.mov --preview    herstellen naar een eigen pad
```

`python dechop.py --help` toont alle opties. `--nummer` en `--frames` horen bij de eigen studio-app van de maker; die kan je negeren.

Voor freezes:

```
python defreeze.py RENDER                            alleen meten
python defreeze.py RENDER UIT.mov                    herstellen
```

In de meting hoort `stap vóór de stilstand tegenover gewone stap` dicht bij 2 te liggen (het frame liep precies één frame voor). Is dat niet zo, dan is het een ander patroon; herstel het dan niet met defreeze.

## Wat de uitvoer zegt

- **spreiding**: hoe ongelijk de beweging loopt. Echt camerabeeld zit rond 0,03 tot 0,2; een render met overgeslagen frames rond 0,2 tot 0,3.
- **bewegingspieken**: frames met een meetbare sprong. Na herstel hoort dit (bijna) nul te zijn.
- **er ontbreken N frames**: zoveel frames zijn overgeslagen.
- **plan**: hoeveel frames blijven en hoeveel bijgerekend worden, per meting. `(gekozen)` is de versie die blijft.
- **NIET HERSTELD**: geen meting was betrouwbaar. Er is niets geschreven. Met `--forceer` toch.
- **LET OP: ... volgt deze bron dus niet**: de render volgt de bron niet frame voor frame (de video was alleen een stijl- of bewegingsreferentie). Niets bij te rekenen.
- **om de 4 frames een dubbele stap**: een andere hapering, van het model zelf. dechop meldt ze; `defreeze.py` herstelt ze.
- **N stilstaande frames** (defreeze): frames die het vorige herhalen, de freezes.
- **bij te rekenen / nog stilstaande frames** (defreeze): frames die bijgerekend worden / freezes die na het herstel overblijven.

Naast de clip komt een `.dechop.json` (of `.defreeze.json`) met de meting en het plan (welke frames bijgerekend zijn: `a`, `b`, `t`).

## Grenzen

- dechop is alleen voor renders die een bronvideo volgen. Bij tekst- of beeld-naar-video wordt niets overgeslagen. defreeze werkt op elke render met het freezepatroon.
- Een shot waarin het onderwerp zelf met horten beweegt (stilvallen en weer vertrekken) wordt geweigerd.
- Over een harde las in de clip wordt nooit gerekend.
- Bij heel snelle, bewegingsonscherpe actie kan een bijgerekend frame wazig zijn. Bekijk de frames die in de `.dechop.json` staan.
- Vergelijk de `spreiding` voor en na. Bij clips met meerdere harde lassen kan het herstel ongelijker lopen dan de render; hou dan het origineel.
- Het patroon 24 × d − 7 is gemeten op onze eigen Seedance-renders. Verandert een modelupdate dat, dan meldt dechop het (`LET OP`) en schrijft het niets.

## Bestanden

- `dechop.py`: meten, plan maken, nameten.
- `defreeze.py`: zoekt en herstelt de freezes; gebruikt de meting en de RIFE van dechop.
- `rife_worker.py`: rekent de frames bij en schrijft de ProRes; draait in de Python van ComfyUI.
- `dechop.cmd`: starter om op te slepen.
- `SKILL.md`: instructies voor Claude Code.

## Met dank aan

Het bijrekenen gebeurt met [RIFE](https://github.com/hzwer/Practical-RIFE) (Huang e.a.), via de implementatie die in [ComfyUI](https://github.com/comfyanonymous/ComfyUI) zit. Geen van beide zit in dit pakket; dechop gebruikt je eigen ComfyUI.

## Licentie

MIT, zie [LICENSE](LICENSE).
