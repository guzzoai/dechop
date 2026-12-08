# dechop

Maakt een schokkerige Seedance-render weer vloeiend, zonder hem te hertimen. Haalt ook de freezes weg die sommige videomodellen zelf maken (`defreeze.py`).

*English: see [README.md](README.md).*

## Het probleem

Heeft een Seedance-job een video als input (video edit, referentie-naar-video), dan komt de render terug met minder frames dan de bron: het grootste aantal van de vorm **8k+1** dat niet boven de bron ligt. Een bron van 96 frames komt terug als 89, 136 als 129, 205 als 201, 228 als 225 (gemeten op bronnen van 24 fps). HappyWan doet hetzelfde met 4k+1 (96 → 93, 136 → 133).

Seedance vertraagt daarvoor niet gelijkmatig. Het toont de bronframes één op één en **slaat er op vaste plaatsen over**. Elke overgeslagen frame is een sprongetje, en de render voelt schokkerig.

De hele clip hertimen (RIFE of `minterpolate` naar N frames, Optical Flow, Speed Warp, een fps-conversie) lost dat niet op: een gelijkmatige retime houdt de ongelijke stappen en rekent elk frame opnieuw uit.

## Wat dechop doet

1. Per renderframe zoekt het uit waar dat in de bron hoort, op twee manieren: door de render met de bron te vergelijken, en uit de beweging in de render zelf.
2. Frames die goed staan blijven ongemoeid. Alleen de overgeslagen frames worden bijgerekend met **RIFE**.
3. Een derde plan laat alle renderframes staan en rekent op elke zichtbare sprong één frame halverwege bij, per shot nooit meer dan dat shot tekortkomt. Dat lukt ook bij clips vol harde lassen, waar de andere twee vaak struikelen.
4. Alle bruikbare plannen worden uitgevoerd; de versie die het gelijkmatigst loopt blijft.
5. Je krijgt een clip met evenveel frames en dezelfde fps als de bron, frame voor frame in sync: een `.mov` in ProRes 422 HQ voor de montage, en op vraag een H.264-kijkkopie. Heeft Seedance zelf een las een frame verschoven, dan blijft het resultaat daar een frame naast de bron, en dechop meldt dat.

Is geen plan betrouwbaar, of loopt de render al even gelijkmatig als de bron, dan schrijft het niets. Loopt een herstel ongelijker dan zowel de render als de bron, dan waarschuwt het dat je beter de render houdt.

Op onze eigen testclips ging een render met 7 overgeslagen frames en 3 harde lassen van `spreiding` 0,275 naar 0,217, zonder zichtbare sprongen meer. Een render van 205 → 201 frames met 6 harde lassen ging van 4 zichtbare sprongen naar 0.

## Freezes: defreeze

Een andere hapering komt van sommige modellen zelf (gezien bij HappyWan-renders): om de 4 frames gaat de beweging stap, stap, dubbele stap, **stilstand**. Het frame vóór de stilstand loopt één frame voor en wordt daarna herhaald. Daarvoor ontbreekt geen frame, dus dechop laat het liggen en meldt `om de 4 frames een dubbele stap` of `LET OP: N stilstaande frames`. Is de render daarnaast ook een paar frames korter dan de bron, gebruik dan eerst defreeze en dechop daarna de uitvoer van defreeze tegen de bron; dechop toont daarvoor beide paden.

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
- **plan**: hoeveel frames blijven en hoeveel bijgerekend worden, per plan: vergeleken met de bron, uit de beweging van de render, of op de sprongen. `(gekozen)` is de versie die blijft.
- **NIET HERSTELD**: geen plan was betrouwbaar. Er is niets geschreven. Met `--forceer` toch.
- **De render loopt al even gelijkmatig als de bron**: er ontbreken een paar frames, maar er zijn geen zichtbare sprongen. Niets te herstellen.
- **LET OP: het herstel loopt ongelijker dan de render en de bron**: hou de render.
- **lassen in het resultaat na frame ...**: lassen die een frame naast de bron blijven staan, omdat Seedance ze verschoof.
- **LET OP: N stilstaande frames**: de render heeft ook freezes; eerst defreeze (dechop toont de paden).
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
- Vergelijk de `spreiding` voor en na. Een herstel kan nog altijd ongelijker uitvallen dan de render; dechop waarschuwt dan, en dan hou je het origineel.
- Het patroon 8k+1 is gemeten op onze eigen Seedance-renders, allemaal met bronnen van 24 fps. Bij een bron van 25 fps aanvaardt dechop beide mogelijke aantallen (100 frames: 89 of 97) tot dat gemeten is. Verandert een modelupdate het patroon, dan meldt dechop het (`LET OP`) en schrijft het niets.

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
