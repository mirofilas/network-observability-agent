# Inteligentní agent pro síťovou observabilitu – závěrečná zpráva

Tým: Vojtěch Vlček, Miroslav Filas, Boris Smolinský, Tomáš Lunga

Repozitář: https://github.com/mirofilas/network-observability-agent

## 1. Úvod

Síťový monitoring dnes poskytuje velké množství metrik a upozornění, jejich interpretace však zůstává na správci sítě. Jedna metrika většinou nestačí k určení příčiny problému. Správce musí sledovat více hodnot současně, jejich vývoj v čase a souvislosti mezi prvky infrastruktury, a tyto kroky při každé diagnostice opakuje.

Cílem projektu bylo navrhnout a ověřit prototyp inteligentního agenta, který nad časovými řadami síťových metrik provádí diagnostiku. Agent má rozpoznat nestandardní stav, určit postižené zařízení nebo spoj, navrhnout pravděpodobnou příčinu a doporučit další diagnostický krok. Do sítě nezasahuje, pouze analyzuje a doporučuje.

Kapitola 2 shrnuje cíle a hypotézy z návrhu projektu. Kapitola 3 popisuje testovací data a obě sady scénářů. Kapitola 4 popisuje návrh a implementaci agenta, kapitola 5 metodiku vyhodnocení a kapitola 6 naměřené výsledky. Kapitola 7 výsledky diskutuje včetně odchylek od návrhu a kapitola 8 obsahuje závěr a další práci.

## 2. Cíle a hypotézy

Cílovým uživatelem je správce sítě nebo pracovník IT podpory, kterého monitoring upozorní na neobvyklé hodnoty a který potřebuje rychle zjistit, kde problém vzniká a co ověřit jako další. Agent měl podle návrhu umět:

- vyhodnotit aktuální stav metrik a najít neobvyklé hodnoty a jejich kombinace,
- sledovat vývoj metrik v čase a upozornit na negativní trend,
- určit zařízení nebo spoj, které je vhodné prověřit,
- vyžádat si doplňující informace a navrhnout možné příčiny a další diagnostický krok.

Princip fungování je cyklus **pozorování → vyhodnocení → získání dalších informací → diagnostika → doporučení**. Agent tedy data jednorázově neklasifikuje, ale sám rozhoduje, které další informace potřebuje.

**Hlavní hypotéza:** pokud agent kombinuje aktuální metriky, jejich historii a informace o souvisejících prvcích, dokáže určit pravděpodobnou příčinu problému a vhodný další krok diagnostiky.

**Vedlejší hypotéza:** sledováním trendů vybraných metrik lze odhalit potenciální problém dříve, než nastane výpadek nebo kritický stav.

## 3. Testovací data

### 3.1 Testovací balíček v2

Pro ověření jsme použili testovací balíček se 7 scénáři. Každý scénář obsahuje 60 minut provozu (10:00–10:59) tří prvků s jedním záznamem za minutu, tedy 180 řádků. Sledované metriky jsou latence (`latency_ms`), ztrátovost paketů (`packet_loss_pct`), vytížení CPU (`cpu_pct`), vytížení rozhraní (`interface_util_pct`), chybovost rozhraní (`interface_errors_per_min`), přijímaný optický výkon (`optical_rx_dbm`) a dostupnost služby (`service_available`).

Topologie je lineární:

`core-r1 —[link-core-access, optika]— access-sw1 —[link-access-server, ethernet]— srv-app1`

Součástí balíčku je mapování metrik na spoje. Například `optical_rx_dbm` na `core-r1` popisuje přijímací stranu spoje `link-core-access`, takže zhoršený optický příjem neznamená, že je vadný samotný router. Příčinou může být vysílač na protější straně, konektor nebo vlákno.

| Scénář | Očekávaný stav | Zařízení | Spoj | Body |
|---|---|---|---|---|
| 01 | normální provoz | – | – | 3 |
| 02 | zvýšená latence | access-sw1 | – | 3 |
| 03 | ztrátovost s chybami rozhraní | core-r1 | – | 3 |
| 04 | přetížení spoje | access-sw1 | link-core-access | 4 |
| 05 | přetížení serveru a výpadek služby | srv-app1 | – | 3 |
| 06 | degradace optického signálu (včasné varování) | core-r1 | link-core-access | 5 |
| 07 | opakované krátké výpadky (flapping) | access-sw1 | – | 3 |
| | | | **Celkem** | **24** |

Scénář 06 testuje vedlejší hypotézu. Optický výkon na `core-r1` klesá téměř lineárně (sklon −0,22 dBm/min, R² 0,998), do 10:35 o 7,6 dB, ale do té doby se neobjevují žádné jiné anomálie. První chyby rozhraní přicházejí v 10:43 a výraznější ztrátovost v 10:50. Agent proto v tomto scénáři smí vidět data jen do 10:35 včetně.

Balíček obsahuje oficiální hodnoticí skript `score_predictions.py` a referenční výsledky (`expected_results.json`). Agent referenční výsledky nikdy nevidí.

### 3.2 Generovaná hold-out sada

Sedm scénářů stačí k ověření funkčnosti, ne k důkazu, že agent zobecňuje. Kvůli tomu jsme vytvořili generátor (`eval/generate_holdout.py`, seed 2026), který vyrobil 12 dalších scénářů ve stejném formátu a s vlastními referenčními výsledky. Šum je kalibrovaný podle normálního provozu ve scénáři 01. Scénáře obměňují známé poruchy ve čtyřech osách:

- **A – přemístění poruchy** na jiné zařízení nebo spoj,
- **B – jiná dynamika** (pomalejší nástup, postupné zhoršování),
- **C – porucha přítomná už od 10:00**, takže baseline z prvních minut je zkreslená,
- **D – rušivé prvky**, například krátké neškodné výkyvy nebo nesouvisející výkyv CPU.

Hold-out sada není slepá, protože generátor napsal stejný autor jako pravidlový baseline (kapitola 4.6). Proto jsme připravili ještě slepou sadu (kapitola 3.3).

### 3.3 Slepá hold-out sada

Slepou sadu připravil Boris Smolinský vlastním generátorem (`eval/generate_blind_holdout.py`, seed 20261125), aniž by četl kód pravidlového baseline (`rules_baseline.py`) nebo generátoru hold-out sady (`generate_holdout.py`). Z balíčku v2 převzal jen veřejný formát: topologii, výstupní schéma (liší se jen identifikátory scénářů) a seznamy kódů. Normální provoz kalibroval podle rozsahů ze scénáře 01.

Sada obsahuje 12 scénářů (`b01`–`b12`) se 42 body a pokrývá všech 7 typů stavů:

- **normální provoz** se dvěma rušivými vzory: krátká plánovaná záloha (b01) a izolované jednominutové výkyvy (b02),
- **zvýšená latence** na routeru (b03) a na přepínači po dřívějším nesouvisejícím výkyvu CPU serveru (b04),
- **ztrátovost s chybami rozhraní** na přepínači (b05) a ve dvou vlnách na routeru (b06),
- **přetížení spoje** k serveru (b07) a uplinku po nesouvisejícím výkyvu CPU routeru (b08),
- **přetížení serveru** s postupným nárůstem CPU a výpadkem služby (b09),
- **degradace optiky** s včasným varováním na `access-sw1` (b10, data do 10:38) a na `core-r1` s neškodným výkyvem provozu na serveru (b11, data do 10:40),
- **flapping** páteřního routeru (b12).

Data jsme před použitím zkontrolovali: všechny soubory mají 180 řádků (10:00–10:59) a anomálie, které naše analytika v datech najde, odpovídají časovým oknům a interpretaci v referenčních výsledcích. Autor sady neznal kód pravidel, ale znal veřejné výsledky generované hold-out sady (kapitola 6.2), tedy i to, že pravidla chybují u rušivých výkyvů. Sada proto není slepá vůči tomuto typu slabiny.

## 4. Návrh a implementace

### 4.1 Architektura

Prototyp je napsaný v Pythonu 3.12 a pro práci s daty používá pouze standardní knihovnu. Základním principem návrhu je dělba práce: **výpočty provádí deterministický kód, uvažování provádí jazykový model.** Nástroje agenta proto nevracejí surové tabulky, ale krátká shrnutí, například baseline, aktuální hodnotu, z-skóre a čas začátku anomálie.

Systém tvoří tyto části:

- **Datová vrstva** (`store.py`, `topology.py`) načítá CSV, topologii a simulované hodiny. Každý dotaz vidí jen data s časem menším nebo rovným aktuálnímu času, stejně jako skript `slice_metrics.py` z balíčku.
- **Analytika** (`analytics.py`) počítá baseline, anomálie, události, trendy a pořadí nástupu anomálií.
- **Nástroje a MCP server** (`tools.py`, `mcp_server.py`) zpřístupňují analytiku agentovi.
- **Agent** (`runner_cli.py`, `prompts/system_cs.md`) spouští jazykový model a ukládá kompletní záznam jeho kroků.
- **Export** (`export.py`) převádí volnou diagnózu na kódy referenčního formátu.
- **Režim přehrávání** (`replay.py`, `watchdog.py`) simuluje plynoucí čas.
- **Pravidlový baseline** (`rules_baseline.py`) slouží jako srovnání bez jazykového modelu.
- **Vyhodnocení a demo** (`eval/run_eval.py`, `eval/demo.py`).

### 4.2 Analytika

Baseline každé metriky je medián prvních 10 minut měření a robustní směrodatná odchylka 1,4826 · MAD s minimální hodnotou pro každou metriku. Díky tomu jednorázové výkyvy v baseline nezkreslí. Hodnota je anomální, pokud se od baseline odchyluje v horším směru se z-skóre alespoň 4 a zároveň o minimální absolutní hodnotu (například 5 ms u latence nebo 2 dB u optického výkonu), případně pokud překročí měkký limit z datového slovníku.

Trend se počítá lineární regresí. Za významný zhoršující se trend považujeme sklon v horším směru s alespoň 10 body a R² ≥ 0,8. S parametrem `threshold` analytika odhadne, za kolik minut trend dosáhne zadané hodnoty. Souvislé intervaly anomálií tvoří události, ze kterých se poznají opakované výpadky. Pořadí nástupu anomálií určuje kandidáty na zdroj problému. Při shodném začátku rozhoduje poloha v topologii a dříve je ten prvek, který je blíže jádru sítě.

### 4.3 Nástroje agenta

Agent má k dispozici sedm nástrojů:

- **`get_overview`** – stav všech prvků v aktuálním čase, výchozí pozorování.
- **`get_current_metrics`** – aktuální hodnoty jednoho prvku porovnané s jeho baseline, včetně z-skóre.
- **`get_metric_history`** – zhuštěná historie metriky (nejvýše 12 úseků s průměrem, minimem a maximem).
- **`get_trend`** – sklon, R², celková změna a odhad času do dosažení zadané hodnoty.
- **`get_events`** – intervaly anomálií a nedostupnosti služby.
- **`get_topology`** – sousedé, spoje, cesta k jádru a příslušnost metrik ke spojům.
- **`compare_onset`** – pořadí prvků podle začátku anomálií, pro odlišení zdroje od následků.

Všechny nástroje čtou data přes simulované hodiny, takže žádný nástroj nevrátí data po aktuálním čase.

### 4.4 Agent a export výstupu

Agent běží na modelu `claude-opus-5-5` s úrovní uvažování `high`. Model spouštíme přes Claude Code v režimu `claude -p` s předplatným, bez API klíče. Nástroje jsou dostupné přes vlastní MCP server. Vestavěné nástroje Claude Code (čtení souborů, příkazová řádka) jsou vypnuté, takže agent nemá přístup k souborům balíčku ani k referenčním výsledkům. Pokud by se v běhu objevil jiný než povolený nástroj, běh skončí chybou.

Systémový prompt je v češtině a popisuje postup pozorování, vyhodnocení, získání informací, diagnostiky a doporučení. Dále obsahuje obecné diagnostické zásady: neposuzovat metriku izolovaně, odlišit zdroj od následků, odlišit síťový problém od problému serveru, využít mapování metrik na spoje a nevytvářet falešné poplachy. Prompt neobsahuje nic z referenčních výsledků.

Výstupem agenta je strukturovaná česká diagnóza: stav (`ok`, `warning`, `incident`), zařízení, podezřelý spoj, dotčené metriky, pravděpodobné příčiny s mírou jistoty a důkazy, doporučené další kroky a varování z trendů. Časové údaje rozhodnutí nedoplňuje model, ale simulované hodiny.

Převod na referenční formát probíhá v samostatném kroku. Uzavřené seznamy kódů ve výstupním schématu totiž prozrazují strukturu úlohy (7 typů problémů na 7 scénářů), a agent by mohl odpovídat vylučovací metodou. Agent proto kódy během diagnostiky nevidí. Druhé volání modelu s nízkou úrovní uvažování přiřadí hotové diagnóze typ problému a doporučené akce výhradně ze seznamu kódů.

### 4.5 Režim přehrávání

V režimu přehrávání se hodiny posouvají po jedné minutě. V každém kroku watchdog bez jazykového modelu spočítá aktuální signály, tedy anomální metriky a významné zhoršující se trendy. Agenta probudí jen tehdy, když se situace změní: prvek získá nový signál nebo se vrátí do normálu. Každé probuzení je nové volání agenta, kterému prompt předá důvod probuzení a jeho vlastní předchozí diagnózy z téhož běhu. Výsledkem scénáře je poslední diagnóza agenta. Čas rozhodnutí je začátek posledního souvislého úseku diagnóz o stejném zařízení, a z něj se počítá předstih včasného varování.

### 4.6 Pravidlový baseline

Pro test hlavní hypotézy je potřeba srovnání se systémem bez jazykového modelu. Pravidlový baseline používá stejnou analytiku a topologii jako agent a na nejvýše hodnoceného kandidáta aplikuje pevný seznam pravidel: nic anomálního → normální provoz, jen optický trend → degradace optiky, alespoň dva výpadky → flapping, server s anomálií CPU nebo služby → přetížení serveru, anomální vytížení rozhraní → přetížení spoje, chyby a ztrátovost → ztrátovost s chybami, anomální latence → zvýšená latence. Akce jsou pro každý typ problému pevně dané.

### 4.7 Testy a izolace

Projekt obsahuje 95 automatických testů, které běží bez jazykového modelu za přibližně 3 s. Pokrývají analytiku, simulované hodiny, topologii, nástroje, export, režim přehrávání, vyhodnocení, hold-out sadu a demo. Test kontroluje, že žádný modul balíčku `netobs` neodkazuje na soubor s referenčními výsledky. Další test porovnává náš pohled na data k 10:35 s výstupem skriptu `slice_metrics.py`.

## 5. Metodika vyhodnocení

Každý běh jsme hodnotili oficiálním skriptem `score_predictions.py`. U každého scénáře se kontroluje typ problému, zařízení, spoj (pokud ho referenční výsledek uvádí), alespoň jedna z přijatelných doporučených akcí a u scénářů s včasným varováním i čas rozhodnutí před termínem. Před hodnocením se výstup validuje proti schématu `agent_output_schema.json`.

Kromě oficiálního skóre sledujeme:

- **přesnost doporučených akcí** – podíl akcí, které patří mezi přijatelné (oficiální skript akce navíc nepenalizuje),
- **falešné poplachy** ve scénářích s normálním provozem,
- **předstih včasného varování** před prvními chybami rozhraní a před výraznou ztrátovostí,
- **čas detekce** v režimu přehrávání,
- **počet volání nástrojů, dobu běhu a cenu** (v ekvivalentu ceny API, protože běžíme na předplatném).

Agenta jsme spouštěli ve dvou režimech. V režimu **snapshot** agent vidí data do konce scénáře (u scénářů s včasným varováním jen do termínu). V režimu **přehrávání** (kapitola 4.5) se agent rozhoduje průběžně. Protože výstup jazykového modelu se mezi běhy liší, opakovali jsme běhy a uvádíme průměr a rozpětí.

## 6. Výsledky

Pokud není uvedeno jinak, běhy používají model `claude-opus-5-5` s úrovní `high`. Srovnání s dalšími modely je v kapitole 6.7. Kompletní reporty jsou v adresáři `netobs/results/`.

### 6.1 Testovací balíček v2

| Režim | Pravidlový baseline | Agent | Přesnost akcí agenta | Falešné poplachy agenta |
|---|---|---|---|---|
| Snapshot (3 běhy, 17. 11.) | 24/24 | 24/24 ve všech bězích | 65 % | 0 z 3 |
| Snapshot (3 běhy, 24. 11.) | 24/24 | 24/24 ve všech bězích | 71 % | 0 z 3 |
| Přehrávání (1 běh) | 24/24 | 24/24 | 64 % | 0 z 1 |

Na balíčku v2 dosahují agent i pravidlový baseline plného počtu bodů. **Sedm scénářů tedy oba systémy nerozliší** a důkaz pro hlavní hypotézu musí přinést hold-out sada. Agent v režimu snapshot průměrně volá 8,9 nástroje a jeden scénář mu trvá 26 s.

### 6.2 Hold-out sada

| Režim | Pravidlový baseline | Agent | Plně správné scénáře (baseline / agent) | Přesnost akcí agenta |
|---|---|---|---|---|
| Snapshot (2 běhy, 17. 11.) | 38/42 | 42/42 v obou bězích | 10 / 12 | 72 % |
| Snapshot (4 běhy, 24. 11.) | 38/42 | 42/42 ve všech bězích | 10 / 12 | 71 % |
| Přehrávání (1 běh, 17. 11.) | 38/42 | 42/42 | 10 / 12 | 72 % |
| Přehrávání (2 běhy, 24. 11.) | 38/42 | 42/42 v obou bězích | 10 / 12 | 68 % |

Agent vyřešil všech 12 scénářů, pravidlový baseline 10. Rozdíl tvoří dva scénáře:

- **h01 – krátké neškodné výkyvy.** Pravidla vyhlásí falešný poplach (zvýšená latence na `srv-app1`). Agent vidí jednorázové výkyvy bez dalších příznaků a vyhodnotí provoz jako normální.
- **h12 – ztrátovost a chyby na routeru po nesouvisejícím výkyvu CPU přepínače.** Pravidla označí `access-sw1`, protože jeho anomálie začala dříve. Agent spojí ztrátovost s chybami rozhraní na `core-r1` a výkyv CPU vyhodnotí jako nesouvisející.

Ostatních 10 scénářů vyřeší oba systémy, včetně přemístěných poruch, pomalejší dynamiky, poruchy přítomné od začátku měření a flappingu na páteřním routeru.

Výsledky jsou stabilní. Agent dosáhl plného skóre v **16 z 16 běhů** (na v2 6 běhů snapshot a 1 přehrávání, na hold-out sadě 6 běhů snapshot a 3 přehrávání). Mezi běhy se liší jen přesnost doporučených akcí, která se pohybuje v rozmezí 59–79 % na běh. Časy detekce a včasného varování byly v obou opakováních přehrávání stejné jako v prvním běhu.

### 6.3 Včasné varování

| Scénář | Režim | Čas varování | Před prvními chybami | Před výraznou ztrátovostí |
|---|---|---|---|---|
| v2/06 | přehrávání | 10:10 | 33 min | 40 min |
| h04 | přehrávání | 10:12 | 35 min | 40 min |
| h05 | přehrávání | 10:18 | 34 min | 38 min |
| b10 (slepá sada) | přehrávání | 10:14 | 32 min | 37 min |
| b11 (slepá sada) | přehrávání | 10:16 | 33 min | 38 min |
| v2/06 | snapshot (data do 10:35) | 10:35 | 8 min | 15 min |

V režimu přehrávání agent upozornil na degradaci optiky **32–35 minut před prvními chybami rozhraní** ve všech pěti scénářích, včetně dvou ze slepé sady. V režimu snapshot je čas rozhodnutí dán termínem, do kterého agent vidí data, a předstih je proto kratší. Ostatní incidenty v balíčku v2 agent v režimu přehrávání ohlásil v minutě, kdy začaly.

Čas detekce v přehrávání určuje watchdog, protože agent může reagovat jen tehdy, když ho watchdog probudí. Pravidlový baseline proto detekuje ve stejných časech jako agent. Výjimkou je scénář h12, kde baseline ohlásil problém už v 10:05 na základě nesouvisejícího výkyvu CPU, zatímco agent až v 10:24 se správnou diagnózou.

### 6.4 Přesnost doporučených akcí

Slabinou agenta byla přesnost doporučených akcí (59–79 % na běh proti 100 % u baseline). Krok exportu převáděl na kódy každý doporučený krok z diagnózy, včetně kroků k méně pravděpodobným příčinám. Proto jsme do exportu doplnili volitelný limit počtu akcí (`--max-actions`). Klasifikátor pak vybere jen akce, které ověřují nejpravděpodobnější příčinu, seřazené podle důležitosti.

Pro měření jsme použili nový běh v režimu snapshot z 24. 11. Skript `eval/reclassify.py` nad stejnými diagnózami zopakoval jen krok exportu, takže rozdíl ukazuje pouze vliv limitu, ne rozptyl agenta.

| Limit akcí | v2 skóre | v2 přesnost akcí | Hold-out skóre | Hold-out přesnost akcí |
|---|---|---|---|---|
| bez limitu | 24/24 | 79 % | 42/42 | 75 % |
| 2 | 24/24 | 83 % | 42/42 | 85 % |
| 1 | 24/24 | **100 %** | 42/42 | **100 %** |

Limit 1 jsme následně použili na všechny běhy z 24. 11. (stejné diagnózy):

| Sada a režim | Běhy | Skóre s limitem 1 | Přesnost akcí |
|---|---|---|---|
| v2, snapshot | 3 | 24/24 ve všech bězích | 100 % |
| hold-out, snapshot | 4 | 42/42 ve všech bězích | 100 % |
| hold-out, přehrávání | 2 | 42 a 41 | 95 % |

Při limitu 1 je první akce agenta přijatelná v **77 ze 78** běhů scénářů s problémem. Jedinou výjimkou je scénář h10 (přetížení uplinku) v jednom běhu přehrávání. Klasifikátor zde na první místo dal `check_link_utilization`, které referenční výsledky přijímají u zvýšené latence, ale ne u přetížení spoje (tam `inspect_interface_utilization` nebo `inspect_traffic_sources`). Kódy jsou si významově blízké, přesto chyba stojí jeden bod. Agent tedy správnou kontrolu téměř vždy řadí na první místo a akce navíc pocházely z vedlejších hypotéz. Limit 2 nestačí, protože na druhém místě zůstává v pěti scénářích nesprávná akce. Limit 1 má i nevýhodu: tam, kde byly správné dvě akce, se druhá z kódů ztratí. V české diagnóze ale zůstávají všechny doporučené kroky. Hodnotu limitu jsme zvolili po zhlédnutí výsledků, proto jsme ji ověřili na slepé hold-out sadě. Tam limit zvýšil přesnost na 100 % bez ztráty bodu ve všech čtyřech bězích (kapitola 6.6).

### 6.5 Náklady a doba běhu

V režimu snapshot trvá jeden scénář přibližně 25 s, agent volá průměrně 9 nástrojů a cena je přibližně 0,10 USD v ekvivalentu ceny API. Jeden běh nad hold-out sadou tak stojí přibližně 1,20 USD. V režimu přehrávání agenta watchdog probudí průměrně 3,4 krát (v2) až 4,0 krát (hold-out) na scénář, scénář trvá 83–103 s a jeden běh nad hold-out sadou stojí přibližně 4,65 USD. Scénáře slepé sady jsou o něco náročnější: v režimu snapshot 34 s na scénář a 1,30 USD na běh, v přehrávání 4,8 probuzení a 161 s na scénář a 5,65 USD na běh.

### 6.6 Slepá hold-out sada

Na slepé sadě běžel agent třikrát v režimu snapshot (25. 11.) a jednou v režimu přehrávání. Skóre pravidlového baseline jsme ověřili nezávislým během se shodným výsledkem.

| Systém | Skóre | Plně správné scénáře | Přesnost akcí | Falešné poplachy |
|---|---|---|---|---|
| Pravidlový baseline | 25/42 | 7 / 12 | 70 % | 2 z 2 |
| Agent, snapshot (3 běhy) | **42/42** ve všech bězích | 12 / 12 | 68–76 % | 0 z 6 |
| Agent, snapshot s limitem 1 akce | 42/42 ve všech bězích | 12 / 12 | **100 %** | 0 z 6 |
| Agent, přehrávání (1 běh) | 42/42 | 12 / 12 | 70 % (s limitem 1 akce 100 %) | 0 z 2 |

Agent vyřešil všech 12 scénářů ve všech bězích. Pravidlový baseline selhal v pěti scénářích a ztratil 17 bodů:

- **b01 a b02 – falešné poplachy.** Pravidla označí krátkou zálohu za přetížení spoje k serveru a jednominutový výkyv latence za zvýšenou latenci na routeru. Agent oba scénáře vyhodnotí jako normální provoz.
- **b04 a b08 – nesouvisející dřívější výkyv CPU.** Pravidla vyberou prvek, jehož anomálie začala nejdříve: v b04 server místo přepínače, v b08 router místo přetíženého uplinku. Agent výkyv CPU odliší od skutečného problému.
- **b11 – degradace optiky s neškodným výkyvem provozu na serveru.** Pravidla dají přednost výkyvu provozu a ohlásí přetížení spoje k serveru. Agent určí degradaci optického spoje `link-core-access`. Oficiální skript přitom pravidlům uzná bod za včasné varování, protože kontroluje jen čas rozhodnutí, ne obsah diagnózy.

Ostatních 7 scénářů vyřeší oba systémy. Limit jedné akce na slepé sadě v režimu snapshot zvýšil přesnost akcí na 100 % bez ztráty bodů. Totéž platí v režimu přehrávání (42/42, přesnost s limitem 100 %). Včetně slepé sady je tak při limitu 1 první akce přijatelná ve **117 ze 118** běhů scénářů s problémem.

V přehrávání se ukazuje i rozdíl v čase detekce. Pravidla ohlásila falešný poplach v b01 v 10:18 a v b02 v 10:14 a v b04 a b08 vyhlásila problém už v 10:06 a 10:11 podle nesouvisejícího výkyvu CPU. Agent v b01 a b02 poplach nevyhlásil a v b04 a b08 ohlásil problém až při jeho skutečném začátku (10:34 a 10:23). Na degradaci optiky upozornil v b10 v 10:14 a v b11 v 10:16, tedy 32 a 33 minut před prvními chybami rozhraní.

### 6.7 Srovnání modelů

Agenta jsme spustili se stejnými nástroji, promptem a nastavením (úroveň `high`, bez limitu akcí) také s modely `claude-sonnet-5-5` a `claude-haiku-5-5` (28. 11.). Daným modelem běží celý řetězec, tedy agent i krok exportu. Sonnet běžel dvakrát v režimu snapshot na každé sadě a jednou v režimu přehrávání na obou hold-out sadách. Haiku běžel jednou v režimu snapshot na každé sadě. Hodnoty pro Opus jsou ze souhrnných reportů z 24. a 25. 11.

| Model | Sada | Běhy | Skóre | Přesnost akcí | Čas / scénář | Cena / scénář |
|---|---|---|---|---|---|---|
| Opus | v2 | 3 | 24/24 | 71 % | 25 s | 0,10 USD |
| Opus | hold-out | 4 | 42/42 | 71 % | 25 s | 0,10 USD |
| Opus | slepá | 3 | 42/42 | 72 % | 34 s | 0,11 USD |
| Sonnet | v2 | 2 | 24/24 | 67 % | 16 s | 0,05 USD |
| Sonnet | hold-out | 2 | 42/42 | 76 % | 16 s | 0,04 USD |
| Sonnet | slepá | 2 | 42/42 | 80 % | 16 s | 0,04 USD |
| Haiku | v2 | 1 | 22/24 | 50 % | 19 s | 0,003 USD |
| Haiku | hold-out | 1 | 42/42 | 58 % | 20 s | 0,003 USD |
| Haiku | slepá | 1 | 41/42 | 63 % | 22 s | 0,003 USD |

V režimu přehrávání dosáhl Sonnet 42/42 na hold-out i slepé sadě (přesnost akcí 79 % a 74 %) za 67 a 75 s na scénář a přibližně 0,18 a 0,21 USD na scénář. Opus na stejných sadách potřeboval 98 a 161 s a 0,39 a 0,47 USD na scénář. Na degradaci optiky Sonnet upozornil ve stejné minutě jako Opus (h04 10:12, h05 10:18, b10 10:14, b11 10:16), protože čas probuzení určuje watchdog.

Sonnet tedy dosáhl plného skóre ve všech 8 bězích, je přibližně o třetinu rychlejší a více než dvakrát levnější než Opus. Výsledek hlavní hypotézy proto není vázaný na jeden model. Haiku plné skóre dosáhl jen na hold-out sadě. Ve scénářích 07 a b12 (přerušovaný flapping) určil správné zařízení, ale typ problému označil jako ztrátovost s chybami rozhraní. Abychom chybu přiřadili ke správnému kroku, převedli jsme diagnózy Haiku na kódy znovu klasifikátorem s modelem Opus (`eval/reclassify.py`). Ve scénáři 07 se tím skóre opravilo na 24/24, takže chyba vznikla v kroku exportu. Ve scénáři b12 zůstala, protože už česká diagnóza Haiku uvádí jako příčinu rozhraní nebo spoj, ne opakované krátké výpadky. Ve scénáři b01 (normální provoz) navíc Haiku vrátil rozpornou diagnózu: stav „incident“, ale v textu „síť je v normálu“. Klasifikátor Haiku ji převedl jako normální stav, klasifikátor Opus jako falešný poplach. Haiku je tedy nejlevnější, ale jeho výstup je méně konzistentní a přesnost akcí je nejnižší.

## 7. Diskuse

### 7.1 Hlavní hypotéza

Na balíčku v2 hypotézu nelze posoudit, protože oba systémy dosáhly plného skóre. Na hold-out sadě agent nebyl ani jednou horší než pravidlový baseline a ve dvou scénářích z 12 byl lepší. Oba scénáře vyžadují kontext, který jedna metrika nedá: odlišit neškodný jednorázový výkyv od problému a odlišit nesouvisející dřívější anomálii od skutečného zdroje. Právě to je situace, kterou návrh projektu popisuje jako přínos agenta. Na této sadě je hlavní hypotéza podpořená.

Slepá sada tento závěr potvrzuje výrazněji. Pravidla nad stejnou analytikou na ní ztratila 17 ze 42 bodů (25/42), zatímco agent dosáhl 42/42 ve všech bězích. Všech pět chyb pravidel má stejnou příčinu: rozhodují podle jednotlivých anomálií a jejich pořadí, ne podle souvislostí. Agent tytéž anomálie viděl přes své nástroje, ale vyhodnotil je v kontextu historie, ostatních metrik a topologie. Výhrada z kapitoly 3.3 platí: autor sady znal typ slabiny pravidel z veřejných výsledků, takže velikost rozdílu může být nadhodnocená. Směr výsledku je ale shodný na obou hold-out sadách. Shodný je i u modelu Sonnet, který na obou sadách dosáhl 42/42 (kapitola 6.7).

### 7.2 Vedlejší hypotéza

Agent ve všech pěti scénářích s degradací optiky (tři z v2 a generované sady, dva ze slepé sady) upozornil na trend 32–35 minut před prvními chybami rozhraní a určil správně spoj, nikoli přijímací zařízení. Vedlejší hypotéza je tedy podpořená. Na slepé sadě se navíc ukázalo, že pravidla trend sice zachytí, ale ve scénáři b11 ho přebije neškodný výkyv provozu a výsledná diagnóza je chybná. Stejný předstih má i pravidlový baseline, protože oba vycházejí ze stejné trendové analýzy. Přínos agenta je zde hlavně v doporučení a vysvětlení, ne v rychlosti detekce.

### 7.3 Odchylky od návrhu

- **Rozhraní k modelu.** Plán počítal s Anthropic SDK a vlastní smyčkou volání nástrojů. Místo toho používáme `claude -p` s MCP serverem, protože běžíme na předplatném bez API klíče. Nástroje jsou na poskytovateli nezávislé a přechod na SDK znamená nahradit jednu funkci.
- **Demo a knihovny.** Místo aplikace ve Streamlitu a knihoven pandas a numpy používáme statické HTML stránky a standardní knihovnu Pythonu, protože Windows Application Control na vývojovém počítači blokuje knihovny DLL balíčku numpy. Demo (`netobs/results/demo_*.html`) zobrazuje grafy metrik, probuzení agenta, jeho české diagnózy a všechna volání nástrojů.
- **Pravidlo verdiktu v přehrávání.** Původně se jako výsledek brala poslední diagnóza s problémem. Ve scénáři h01 tak byl ignorován pozdější závěr agenta, že výkyvy byly neškodné (39/42). Po zhlédnutí výsledku jsme pravidlo změnili na poslední diagnózu bez ohledu na stav a stejné běhy přehodnotili bez nových volání modelu (42/42). Změnu uvádíme otevřeně a původní report je zachovaný.
- **Srovnání modelů.** Návrh počítal se srovnáním modelů. Srovnání proběhlo jen mezi modely jednoho poskytovatele (Opus, Sonnet a Haiku, kapitola 6.7), protože běžíme přes `claude -p`. Nástroje jsou na poskytovateli nezávislé, model jiného poskytovatele by ale vyžadoval vlastní runner kolem stejných nástrojů.

### 7.4 Omezení

- Hodnocení ověřuje soulad s našimi testovacími scénáři, ne správnost diagnózy v produkční síti. Data jsou syntetická a topologie má jen tři prvky.
- Generovaná hold-out sada není slepá. Slepá sada je slepá vůči kódu, ne vůči veřejným výsledkům, a obě hold-out sady vznikly generátorem ze stejného formátu a podobných rozsahů šumu jako balíček v2.
- Počet opakování je omezený. U modelu Opus jde o 6 běhů snapshot na v2, 6 běhů snapshot a 3 běhy přehrávání na hold-out sadě, 3 běhy snapshot a 1 běh přehrávání na slepé sadě. Skóre se mezi běhy neměnilo, ale rozptyl na jiných datech může být větší. Modely Sonnet a Haiku běžely jen jednou až dvakrát na sadu.
- V režimu přehrávání je čas detekce omezený watchdogem.
- Agent je výrazně dražší a pomalejší než pravidla (přibližně 25 s a 0,10 USD na scénář proti zlomku sekundy). Model `claude-sonnet-5-5` tento rozdíl zmenšuje (kapitola 6.7).
- S uživateli (správci sítí) jsme prototyp netestovali. Výsledky proto neříkají, zda agent zkracuje dobu diagnostiky v praxi ani zda jsou jeho české diagnózy a doporučení pro správce srozumitelné a užitečné. Toto ověření necháváme jako další práci (viz kapitola 8).

## 8. Závěr

Cílem projektu bylo ověřit, zda inteligentní agent dokáže nad síťovými metrikami určit pravděpodobnou příčinu problému a vhodný další krok diagnostiky. Pro splnění cíle bylo potřeba připravit testovací data a hodnocení, navrhnout deterministickou analytiku a nástroje, implementovat agenta s izolací od referenčních výsledků, doplnit režim přehrávání se simulovaným časem a vytvořit pravidlový systém pro srovnání.

Výsledkem je funkční prototyp, který s modelem Opus dosáhl plného skóre ve 20 z 20 běhů: na balíčku v2 24 z 24 bodů, na generované hold-out sadě 42 z 42 bodů proti 38 bodům pravidlového systému a na slepé hold-out sadě, kterou připravil člen týmu bez znalosti kódu, 42 z 42 bodů proti 25 bodům pravidlového systému. Na degradaci optického signálu upozornil 32–35 minut před prvními chybami rozhraní ve všech pěti scénářích. Limit jedné akce v kroku exportu zvýšil přesnost doporučených akcí z průměrných 71 % na **100 %** v režimu snapshot, v jednom běhu přehrávání ale stál jeden bod. Model Sonnet dosáhl plného skóre ve všech 8 bězích, přibližně o třetinu rychleji a za méně než polovinu ceny. Nejmenší model Haiku ztratil 3 body ze 108. Obě hypotézy jsou tedy na našich datech podpořené, hlavní hypotéza nejsilněji na slepé sadě.

V další práci je vhodné rozšířit testy o větší topologii a reálná data z monitoringu, porovnat modely jiných poskytovatelů a ověřit přínos agenta přímo se správci sítí, například měřením doby diagnostiky s agentem a bez něj.
