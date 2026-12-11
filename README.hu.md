[English](README.md) · **Magyar**

# kesesfigyelo-mcp

[![CI](https://github.com/bozsikarmand/budapest-transit-delays-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/bozsikarmand/budapest-transit-delays-mcp/actions/workflows/ci.yml)

Csak olvasó [Model Context Protocol](https://modelcontextprotocol.io)-szerver, amellyel egy AI-asszisztens a budapesti közösségi közlekedés megbízhatóságáról szóló kérdésekre tud válaszolni, valamint egy kiértékelő keretrendszer, amely azt méri, mennyire jól használják a különböző modellek.

Az adatok a **Késésfigyelőből** származnak: ezt a megfigyelőrendszert én építettem, percenként gyűjti a BKK GTFS-Realtime adatfolyamait, és vonalanként, óránként és naponként összesíti a késéseket. Élő oldal: [kesesfigyelo.armands.dev](https://kesesfigyelo.armands.dev); forráskód: [budapest-transit-delays-v3](https://github.com/bozsikarmand/budapest-transit-delays-v3). A szerver csak a nyilvános JSON API-t olvassa, így nincs szüksége adatbázis-hozzáférésre és titkos kulcsra.

**Állapot:** aktív, 0.1.0-s verzió, 2026 novemberében indult.

```mermaid
flowchart LR
    BKK[BKK GTFS-Realtime] -->|percenként| W[Késésfigyelő v3<br/>Cloudflare Workers + D1]
    W -->|nyilvános JSON API| M[kesesfigyelo-mcp<br/>FastMCP, Python]
    M -->|stdio vagy HTTP| C[MCP-kliens<br/>Claude Code, Claude Desktop, …]
    M -->|folyamaton belül, rögzített fixture-ök| E[mcp-grounded-evals<br/>Groq, Ollama]
```

## Gyorsindítás bírálóknak

Python 3.12+ és [uv](https://docs.astral.sh/uv/) szükséges. Semmihez nem kell fiók vagy kulcs.

```bash
git clone https://github.com/bozsikarmand/budapest-transit-delays-mcp.git && cd budapest-transit-delays-mcp
uv sync
uv run pytest                              # 15 teszt rögzített fixture-ökön, hálózat nélkül
uv run kesesfigyelo-mcp --offline          # MCP-szerver stdio-n, a tests/fixtures adataiból válaszol
uv run kesesfigyelo-mcp                    # MCP-szerver stdio-n, élő API (kesesfigyelo.armands.dev)
```

Egy eszköz MCP-kliens nélkül is meghívható a FastMCP folyamaton belüli kliensével:

```bash
uv run python -c "
import asyncio
from fastmcp import Client
from kfg_mcp import server
from kfg_mcp.offline import offline_api
server.set_api(offline_api())
async def main():
    async with Client(server.mcp) as c:
        print((await c.call_tool('get_network_overview', {'top': 3})).content[0].text)
asyncio.run(main())"
```

Az eszközök interaktívan az MCP Inspectorral is böngészhetők (Node.js kell hozzá):
`npx @modelcontextprotocol/inspector uv run kesesfigyelo-mcp --offline`.

## Eszközök

| Eszköz | Mire válaszol |
|---|---|
| `find_routes` | Melyik vonal a „6”, a „907A” vagy az „M2”? Keresés név és járműtípus szerint. |
| `get_network_overview` | A hálózat medián késése, a jelenleg leginkább késő vonalak, óránkénti trend. |
| `get_line_report` | Egy vonal napi és óránkénti késései, a megállók, ahol a késés felhalmozódik, a mai percenkénti mediánok. |
| `get_alerts` | A ma rögzített forgalmi értesítések, igény szerint egy vonalra szűrve. |
| `get_live_vehicles` | Pozíciót küldő járművek vonalanként vagy egy adott vonalon. |
| `get_data_quality` | A gyűjtő rendelkezésre állása, a letöltések eredménye, a menetrendi feloldás aránya, a forrás állapota. |

Minden eszköz `readOnlyHint` jelölésű. Minden eredményre ugyanazok a konvenciók érvényesek: a késés percben értendő (a negatív érték korai indulást jelent), a `late` legalább 5 perces késést jelent, az időpontok UTC és Europe/Budapest szerint is szerepelnek. Ha egy időszakra nincs adat, az eredmény ezt kifejezetten kimondja, így a modellnek nincs oka találgatni. A szerver ezeket a szabályokat MCP-utasításként (instructions) is átadja a kliensnek.

## Felépítés

```
src/kfg_mcp/
  __main__.py   belépési pont: stdio, --http, --offline
  server.py     FastMCP-szerver, a hat eszköz és a szerverutasítások
  client.py     HTTP-kliens a Késésfigyelő API-hoz, memóriabeli TTL-gyorsítótár, újrapróbálás
  offline.py    rögzített fixture-öket szolgál ki az élő API helyett
  config.py     beállítások környezeti változókból
tests/          pytest-tesztek és rögzített API-válaszok (tests/fixtures/)
evals/          golden set, suite és plugin az mcp-grounded-evalshoz, eredmények
scripts/        record_fixtures.py: új fixture-ök rögzítése az élő API-ból
```

## Futtatás

Python 3.12+ és [uv](https://docs.astral.sh/uv/) szükséges.

```bash
uv sync
uv run kesesfigyelo-mcp            # stdio
uv run kesesfigyelo-mcp --http     # streamable HTTP a 127.0.0.1:8000 címen (--host, --port módosítja)
```

**Claude Code / Claude Desktop** (`.mcp.json` vagy a Desktop konfigurációja):

```json
{
  "mcpServers": {
    "kesesfigyelo": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/budapest-transit-delays-mcp", "kesesfigyelo-mcp"]
    }
  }
}
```

### Offline mód

A `--offline` kapcsoló (vagy a `KFG_FIXTURES=/path/to/fixtures` változó) az élő oldal hívása
helyett a `tests/fixtures/` könyvtárban rögzített API-válaszokat szolgálja ki (lásd
`tests/fixtures/RECORDED_AT`), így a szerver Claude Desktopban akkor is működik, ha a
kesesfigyelo.armands.dev nem érhető el. Az adat pillanatkép: a „ma” és a „most” a rögzítés
idejét jelenti, és csak a rögzített vonalakhoz (`line_*.json`) van vonaljelentés; a többi vonal
hibát ad.

```json
{
  "mcpServers": {
    "kesesfigyelo-offline": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/budapest-transit-delays-mcp", "kesesfigyelo-mcp", "--offline"]
    }
  }
}
```

Új fixture-ök az élő API-ból rögzíthetők: `uv run python scripts/record_fixtures.py`.

### Beállítások

Minden beállítás opcionális, mert az API nyilvános:

| Változó | Szerepe |
|---|---|
| `KFG_API_BASE` | A Késésfigyelő API alap-URL-je (alapértelmezés: az élő oldal) |
| `KFG_HTTP_TIMEOUT` | HTTP-időtúllépés másodpercben |
| `KFG_HTTP_RETRIES` | Újrapróbálások száma átmeneti hibánál |
| `KFG_FIXTURES` | Fixture-könyvtár; bekapcsolja az offline módot |
| `GROQ_API_KEY` | Csak a kiértékelő futtatóhoz, Groq-modellekkel |

A válaszokat a szerver memóriában gyorsítótárazza (végponttól függően 30 másodperctől 1 óráig), hogy kicsi maradjon az API terhelése.

## Kiértékelés

Az `evals/` azt méri, hogy egy modell ezekkel az eszközökkel a megfelelő eszközt választja-e, a megfelelő argumentumokat adja-e át, a helyes számokat közli-e, és beismeri-e, ha nincs adat.

- **Golden set** (`evals/golden.yaml`): 46 kérdés magyarul és angolul. A várt értékek nincsenek beégetve; mindegyik a `tests/fixtures/` rögzített API-válaszaira mutat, így a fixture-ök újrarögzítése után is helyesek maradnak.
- **Esetenkénti ellenőrzések**: eszközválasztás, argumentumok, tények tűréshatáron belül, *megalapozottság* (a válasz minden tizedes számának szerepelnie kell valamelyik eszköz kimenetében), elutasítás adat nélküli kérdésnél, „nem található” ismeretlen vonalnál, a válasz nyelve.
- **Futtató és pontozás**: az [mcp-grounded-evals](https://github.com/bozsikarmand/mcp-grounded-evals), egy önálló csomag, amely ennek a projektnek az eval-kódjából nőtt ki. Az `evals/suite.yaml` írja le a beállítást; az `evals/plugin.py` tartalmazza, ami ennek a szervernek a sajátja (az offline adatforrás, négy számított érték, a vonalak rövid neve). Bármely OpenAI-kompatibilis végpont meghajtja az eszközöket, folyamaton belül, a fixture-ökön. Csak ingyenes lehetőségek: a Groq ingyenes csomagja és egy helyi Ollama. A futások modellenként, esetenként, fixture-önként és szerverkódonként gyorsítótárazódnak (a `--no-cache` kikapcsolja, az `--ids` csak a megadott eseteket futtatja).

```bash
uv sync --group eval
uv run --group eval mcp-evals validate evals/suite.yaml
uv run --group eval mcp-evals run evals/suite.yaml --model groq:openai/gpt-oss-120b
uv run --group eval mcp-evals run evals/suite.yaml --model ollama:qwen3:8b
uv run --group eval mcp-evals report evals/results/2026-12-01-*.json
```

A Groqhoz `GROQ_API_KEY` kell (ingyenes kulcs: console.groq.com). A futtató a környezetből veszi
(`GROQ_API_KEY=... uv run --group eval mcp-evals run ...`) vagy a
`~/.config/kesesfigyelo-mcp/.env` fájlból (formátum: `.env.example`); az exportált változó az erősebb.
Kulcs soha nem kerül a repóba. Az Ollamához nem kell kulcs, csak egy helyi `ollama serve` a letöltött modellel.

### Eredmények (2026-12-01-én rögzített fixture-ök, 46 eset)

Második futás, miután az eszközleírások felsorolják a visszaadott mezőket, és a futtató átadja a modellnek a szerver MCP-utasításait (ahogy egy MCP-kliens is teszi). Zárójelben az aznapi első futás eredménye.

| Modell | Sikeres | Medián idő kérdésenként | Megjegyzés |
|---|---|---|---|
| `openai/gpt-oss-120b` (Groq) | 42/46 (41) | 14 s | Három nem létező vonalra „nincs adat” választ ad „nincs ilyen vonal” helyett; egyszer körbe-körbe kereste a 4-6-os villamost. |
| `qwen3:8b` (Ollama, helyi CPU) | 41/46 (38) | 137 s | Egyszer még eszközhívás nélkül válaszolt; egy hibás darabszám; egyszer összekeverte a 2-es villamost az M2-es metróval; egyszer angol kérdésre magyarul válaszolt. Offline, költség nélkül fut. |
| `qwen/qwen3.8-27b` (Groq) | – (44/46) | 22 s | A második futás elérte az ingyenes csomag napi tokenkorlátját, és nem fejeződött be; a commitolt eredményfájl az első futásé. |

A golden set lefedi a hálózati áttekintést, az egyes vonalakat (napi, óránkénti és megállószintű bontásban), az élő járműveket, az értesítéseket, az adatminőséget, a kétértelmű és ismeretlen vonalakat, valamint az adat nélküli kérdéseket, mindkét nyelven.

Amit a futások magáról a szerverről mutattak:

- A vonaljelentés eredetileg 24 óránkénti sort adott vissza, soronként öt megállóval (kb. 19 KB), ami egyetlen kérésben túllépte a Groq ingyenes csomagjának percenkénti 8000 tokenes korlátját. Az alapértelmezés most 6 óra és óránként három megálló (kb. 5 KB); a `hours` és a `days` továbbra is növelhető.
- Az első futásban néhány hiba a beállításból, nem a modellekből eredt: a futtató nem adta át a szerver MCP-utasításait (amelyek a `late` jelentését legalább 5 perces késésként határozzák meg), az eszközleírások pedig nem sorolták fel a visszaadott mezőket, így a modellek nem láthatták, hogy a napi sorok a 90. percentilist és a megfigyelések számát is tartalmazzák. A kettő javítása a két befejezett modellnél egy, illetve három esettel javított.

Teljes átiratok: `evals/results/`. Az eredmények még a projekt saját futtatójával készültek, mielőtt az mcp-grounded-evalsra állt át. Az `mcp-evals rescore` minden tárolt eredményt reprodukál, és a gyorsítótár ujjlenyomata sem változott.

## Fejlesztés

```bash
uv run pytest            # eszköztesztek rögzített fixture-ökön, hálózat nélkül
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

A CI (GitHub Actions, `.github/workflows/ci.yml`) minden `main` ágra történő pushnál és pull requestnél lintet, formázás-ellenőrzést, szigorú típusellenőrzést és teszteket futtat. LLM-hívás a CI-ban soha nem fut.

## Korlátok

- A válaszok csak annyira jók, amennyire a Késésfigyelő adatai. Ha a gyűjtőben kiesés van, a válaszokban is lesz; a `get_data_quality` a mindenkori állapotot jelzi.
- A megállószintű késések csak 2026-11-30-tól megbízhatók: egy korábbi összesítési hiba a Késésfigyelő v3-ban megállóazonosítók helyett listapozíciókat tárolt.

## Licenc és szerző

MIT-licenc, lásd [LICENSE](LICENSE). Készítette Bozsik Armand Viktor AI-segítséggel (Claude Code); az eszközöket és a kiértékelési módszert én terveztem, és minden változtatást átnéztem.
