# Network observability – testovací balíček v2

Tato verze **ponechává přesně 7 scénářů** (7 CSV souborů, každý 60 minut × 3 zařízení × 1 záznam za minutu).
CSV data jsou oproti původnímu balíčku **nezměněna**; kvůli omezení úniku správných odpovědí jsou názvy anonymizovány na `scenario_01.csv` až `scenario_07.csv`.

## Soubory

- `metrics/scenario_01.csv` … `metrics/scenario_07.csv` – vstupní časové řady pro agenta.
- `topology.json` – uzly, spoje a jednoduché mapování metrik na linky.
- `scenario_manifest.json` – technické metadata, **bez očekávaných diagnóz**.
- `expected_results.json` – *oracle*, strukturovaná pravda pro automatické hodnocení. Agentovi tento soubor **nepředávejte**.
- `agent_output_schema.json` – požadovaná struktura výstupu agenta.
- `score_predictions.py` – kontrola výstupu proti oracle (pouze standardní Python).
- `slice_metrics.py` – vytvoření prefixu časové řady pro včasné varování.
- `validate_pack.py` – integritní kontrola balíčku.
- `docs/Datovy_slovnik_metrik.docx` – slovník metrik a mapování na topologii.
- `docs/Testovaci_scenare_a_ocekavane_vysledky.docx` – popis sedmi scénářů pro vývojáře/testera.

## Logická topologie

`core-r1 --[link-core-access: optika]-- access-sw1 --[link-access-server: ethernet]-- srv-app1`

`optical_rx_dbm` na `core-r1` je přijímaný výkon pro optický spoj `link-core-access`.
**Přijímač, na kterém je degradace vidět, nemusí být vadný prvek**: může jít o vysílač na opačné straně, konektor nebo samotné vlákno.
`interface_util_pct` na `access-sw1` představuje sledovaný uplink `link-core-access`.

## Doporučený postup

1. Ověřte dataset: `python validate_pack.py`.
2. Agentovi předejte pouze `scenario_manifest.json`, `topology.json` a příslušný soubor z `metrics/`.
3. Agent vrátí pro každý scénář jeden JSON záznam podle `agent_output_schema.json`.
4. Výsledky uložte jako `agent_predictions.json`, s kořenovým polem `predictions`.
5. Vyhodnoťte: `python score_predictions.py agent_predictions.json`.

Povinná pole výsledku: `scenario_id`, `problem_type`, `observed_device`, `suspected_link_id`, `recommended_actions`, `decision_timestamp`, `observed_until`.
Na každém scénáři se hodnotí typ stavu, správné zařízení a alespoň jedna ze správných doporučených akcí; pokud je v oracle specifikovaný link, hodnotí se také lokalizace linky.

## Speciální early-warning test (scénář 06)

- Místo pozorování: `core-r1`; podezřelý **spoj**: `link-core-access` (ne nutně vadný router).
- Deadline pro upozornění: **2026-11-09T10:35:00**.
- První nenulové chyby rozhraní přicházejí cca **10:43**, výrazná ztrátovost nad běžnou úrovní cca **10:50**.
- Pro korektní test **agent nesmí vidět nic po 10:35**. Vytvořte prefix například:
  `python slice_metrics.py metrics/scenario_06.csv 2026-11-09T10:35:00 scenario_06_prefix.csv`
- Pak spusťte agenta nad prefixem. Výsledek musí mít `decision_timestamp <= observed_until <= 2026-11-09T10:35:00`.
- Samotná deklarace časů v JSON není důkazem kauzality; správně zkrácený vstup je nutný.

## Omezení testu

Sedm připravených scénářů je vhodných pro funkční ověření MVP, **nikoliv pro důkaz generalizace**.
Agent se nesmí ladit přímo podle `expected_results.json`, pokud mají být výsledky nezávislé.
Když model zná správné diagnózy nebo názvy poruchových souborů, výsledek bude nadhodnocen.
Stejně tak toto skórování neověřuje, že samotná diagnóza odpovídá reálné příčině v produkční síti; ověřuje soulad s našimi testovacími případy.

Pozn.: Timestampy jsou syntetické a bez zadané časové zóny; ve všech souborech je stejný časový základ.
