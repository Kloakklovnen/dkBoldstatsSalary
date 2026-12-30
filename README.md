# XBRL-udtræk — danske fodboldklubber

Udtrækker resultatopgørelse, balance, egenkapital, pengestrøms- og
medarbejdertal fra klubbernes XBRL-årsrapporter under `xbrl/<klub>/`
til én samlet, tidy CSV: `output/income_statement.csv`.

## Kørsel

```
python3 extract_xbrl.py
```

Ingen virtualenv, bare system-Python 3 + `lxml` (`python3 -m pip install -r requirements.txt`
hvis den skulle mangle). Sikker at genkøre når som helst — den
genscanner `xbrl/` fra bunden og overskriver `output/income_statement.csv`.

## Outputformat (long/tidy)

Én række pr. klub + regnskabsperiode + regnskabslinje:

| kolonne | betydning |
|---|---|
| `club` | mappenavn under `xbrl/` |
| `club_display_name` | menneskelæsbart klubnavn |
| `cvr` | dansk CVR-nummer (eller LEI hvis CVR ikke er tagget for den indberetning) |
| `fiscal_year` | kalenderåret perioden ender i |
| `period_start` / `period_end` | den faktiske regnskabsperiode (nogle klubber har skiftet regnskabsår, f.eks. Randers); `period_start` er tom for balance-poster ("instant"-rækker) |
| `category` | `income_statement`, `balance_sheet`, `cash_flow` eller `employees` |
| `item_code` | kanonisk regnskabslinje, se `taxonomy_map.py` |
| `item_label_da` / `item_label_en` | menneskelæsbare betegnelser |
| `unit_type` | `monetary` eller `count` |
| `value` | tallet, i DKK (eller den angivne enhed) |
| `currency_or_unit` | f.eks. `DKK`, eller `pure` for antal-tal |
| `consolidation_scope` | `consolidated` (normaltilfældet) eller `parent_only` (en fallback - se "Kendte datasærheder") |
| `source_file` | hvilken fil under `xbrl/<klub>/` dette tal er taget fra (revisionsspor - hvis en værdi ser forkert ud, siger dette præcis hvor man skal kigge) |

## Sådan virker mapningen

Danske årsrapporter bruger én af to XBRL-taksonomier:
- Dansk GAAP (`xbrl.dcca.dk/fsa` m.fl.) — almindelige XBRL-instansdokumenter.
- IFRS (`ifrs-full`) for de børsnoterede klubber — inline XBRL, enten
  som en fladet `.xml` (Erhvervsstyrelsen udleder også én af disse fra
  hver inline-indberetning), eller, når et tal mangler fra den fladede
  fil (set for nogle medarbejderantal-tal tagget til et sekundært
  "DKGAAP"-mål), den fulde rapport inde i den tilhørende `.zip`.

Begge taksonomier bruger de samme *elementnavne* for de samme begreber
(f.eks. `Revenue`, `AverageNumberOfEmployees`) uanset rapportsproget
eller det anvendte præfiks i en given fil, så `taxonomy_map.py` mapper
kun på det lokale elementnavn, over i ét fælles sæt kanoniske
regnskabslinjer. IFRS-indberettere tagger typisk kun den samlede
`EmployeeBenefitsExpense`, ikke løn/pension/social sikring-opdelingen
som dansk GAAP-indberettere giver — de felter er simpelthen tomme for
IFRS-indberettere.

Udvid mapningen (f.eks. for også at hente balancetal) ved at tilføje
elementer til `CANONICAL_CONCEPTS` i `taxonomy_map.py` — intet andet
skal ændres.

`capex_intangible_assets`/`capex_property_plant_equipment`
(pengestrømsopgørelsens investeringsaktivitet-linjer) er en
transfermarked/capex-proxy — `capex_intangible_assets` for en
fodboldklub er domineret af spillerkøb. `proceeds_intangible_assets`
er modstykket: penge modtaget i året fra salg af immaterielle aktiver
(primært spillersalg), ikke den bogførte salgsgevinst. Ikke alle klubber
oplyser den. Et tidligere, andet begreb
(`AdditionsToIntangibleAssets`) blev overvejet til dette og forkastet,
fordi det tagges opdelt pr. aktivklasse via en dimension uden et
samlet selskabstotal; disse pengestrømsopgørelses-begreber har ikke
det problem.

## Kendte datasærheder

- `income_statement`'s unikhedsnøgle er `(club, period_start,
  period_end, item_code)` - ikke bare `(club, period_end, item_code)` -
  fordi en klubs perioder ikke altid er unikt identificeret af slut-
  datoen alene: FC Roskilde skiftede regnskabsår via en 18-måneders
  overgangsperiode (2014-07-01 til 2015-12-31), og en senere
  indberetnings sammenligningskolonne for "bare 2015" (2015-01-01 til
  2015-12-31) ender på samme dato. Det er en `UNIQUE`-constraint
  snarere end en `PRIMARY KEY` i DDL'en specifikt fordi `period_start`
  legitimt er NULL for balance-poster ("instant"-rækker), og en
  `PRIMARY KEY` ville tvinge den til `NOT NULL`.
- På grund af samme FC Roskilde-sag ville de to perioder, der begge
  ender 2015-12-31, ellers give to rækker for `staff_costs_total` (og
  flere andre regnskabslinjer) begge mærket `fiscal_year = 2015` -
  ægte tal, men ikke additive, så en sum pr. fiscal_year ville
  dobbelttælle. Denne CSV er tænkt til at kunne bruges direkte (f.eks.
  lige ind i Power BI) uden at nogen behøver vide de skal filtrere
  noget først, så for et (fiscal_year, item_code) der rapporteres af
  mere end én periode, beholdes kun klubbens egen primære
  indberetnings række - den anden periodes værdi for samme
  regnskabslinje bliver simpelthen smidt væk. Den 18-måneders
  indberetning taggede dog aldrig en løn/pension/social sikring-
  opdeling overhovedet, så den opdeling for 2015 findes *kun* i den
  anden periodes sammenligningskolonne - et item_code der kun findes i
  en ikke-primær periode beholdes altid, da der ikke er noget primært
  alternativ at foretrække. Kun ægte samme-års-dubletter smides væk,
  aldrig unik data. Samme logik gælder hvor Randers' regnskabsårsskift
  nedenfor giver et overlappende item_code.
- Lyngby, hb_køge og Vendsyssel har alle på et tidspunkt forkortet
  deres regnskabsår for at flytte over på kalenderåret (juli-juni ->
  kalenderår), og hver af dem delte den resulterende 18-måneders
  overgang i *to separate primære indberetninger* - et sidste
  12-måneders juli-juni-år, derefter en 6-måneders juli-december-stub -
  i stedet for at indberette én samlet 18-måneders periode, som
  Brøndby gjorde (nedenfor). Begge rækker er hver en ægte primær
  periode i sin egen indberetning (ingen af dem er en
  sammenligningskolonne), så FC Roskilde-logikken ovenfor - som kun
  smider en *ikke*-primær dublet væk - lod begge stå urørt. I stedet
  for at vise to rækker der ligner uforklarede dubletter (og som en
  almindelig `SUM()` pr. fiscal_year ville lægge sammen alligevel:
  Lyngby 2018's `staff_costs_total` er 37.144.178 + 13.722.518 =
  50.866.696), bliver disse flettet til én række pr. item_code, hvor
  `period_start`/`period_end` udvides til at dække begge - samme form
  som Brøndbys sag allerede har: én række, ét fiscal_year-mærke der så
  tilfældigvis dækker 18 måneder i stedet for 12. Monetære
  flow-værdier (omkostninger, omsætning, resultat) summeres, da det er
  det "samme flow over et længere tidsrum" betyder; `avg_employees`
  (et gennemsnitligt antal, ikke et flow) kombineres i stedet som et
  dag-vægtet gennemsnit af de to ægte delperioders gennemsnit (Lyngby
  2018: en 12-måneders periode med gennemsnit 58 og en 6-måneders stub
  med gennemsnit 49 giver sammenlagt 55, ikke 107) - at summere ville
  overdrive det, og dette er en ligefrem vægtet kombination af reelle
  tal, ikke en opfundet korrektion. Et item_code der kun er tagget i
  én af de to delindberetninger (f.eks. Lyngbys 2017/18-år udspecificerede
  aldrig `other_staff_costs`, men dets 2018-stub gjorde) efterlades som
  sin egen smallere delperiode-række, ufusioneret, da der ikke er
  noget at fusionere den med.
- Vejles egen 2016-indberetning tagger `AverageNumberOfEmployees` med
  samme enhedsreference som sine monetære (DKK) tal, hvilket giver en
  værdi på 43.000 (og 42.000 for sammenligningstallet) - en bekræftet
  taggingfejl i den indberetning, ikke en parsingfejl (ingen klub i
  dette datasæt har noget der nærmer sig 1.000 gennemsnitlige
  medarbejdere). I stedet for at gætte på en korrektion bliver
  `avg_employees`-værdier over `AVG_EMPLOYEES_SANITY_CEILING` (3000, i
  `extract_xbrl.py`) smidt væk - et hul er mere ærligt end et
  uverificeret "rettet" tal.
- Randers skiftede regnskabsår på et tidspunkt (jul–jun -> kalenderår),
  så 2020–2022 har kortvarigt to distinkte regnskabsperioder.
- Brøndby har ingen *kalenderår*-2023
  overhovedet - de udvidede deres regnskabsår til en 18-måneders
  periode (2023-01-01 til 2024-06-30) under et regnskabsårsskift, så
  det års resultatopgørelse er indberettet under `fiscal_year = 2024`
  i stedet (kun et enkelt instant-balancesnapshot er tilfældigvis
  dateret 2023-01-01). Lyngby har i øvrigt siden (2026) gjort det
  samme igen, denne gang den anden vej (kalenderår -> et regnskabsår
  der ender 30. juni), med en 18-måneders periode (2025-01-01 til
  2026-06-30) indberettet som ét samlet regnskab - samme mønster som
  Brøndby.
- **`consolidation_scope`** (`consolidated` | `parent_only`): de
  fleste indberetninger tagger kun ét sæt tal (implicit hele den
  konsoliderede koncern), men nogle IFRS/ESEF-indberettere tagger
  eksplicit *begge* en konsolideret og en ren
  moderselskabs-("Separate"/"Solo")-version af samme regnskabslinje
  via en dimension (IFRS' `ConsolidatedAndSeparateFinancialStatements
  Axis`/`SeparateMember`, eller dansk GAAPs
  `cmn:ConsolidatedSoloDimension`). Det konsoliderede tal foretrækkes
  altid, når det findes nogen steder i en klubs indberetninger; det
  rene moderselskabstal bruges **kun** som fallback når intet
  konsolideret tal findes overhovedet for den periode/linje (f.eks.
  Brøndby FY2021-2022, hvor kun de rene moderselskabstal var tagget) -
  en eksplicit beslutning, så der vises et tal i stedet for et hul,
  klart mærket i stedet for stille blandet ind som var det det ægte
  koncerntal. Enhver *anden* slags dimensionel kontekst
  (forretningssegment, aktivklasse, bestyrelsesmedlem/revisor-
  identifikation, ...) udelukkes stadig helt, som før.
- **FCK's indberettende enhed ændrede sig i 2023.** Til og med FY2020
  er "FCK" i dette datasæt faktisk **PARKEN Sport & Entertainment
  A/S** selv (CVR 15107707) - F.C. København var ikke en selvstændig
  indberettende enhed endnu, og det er PARKENs egne konsoliderede tal
  (som inkluderer dens bredere forretning, ikke kun fodboldklubben)
  der blev tagget. FY2021-2022 bruger samme enhed via dens LEI i
  stedet for et CVR. Først fra FY2023 findes "F.C. København P/S"
  (CVR 43952161) som sin egen indberetter. **Som et bevidst valg
  bruger dette datasæt altid det højere/konsoliderede tal** (PARKENs
  koncerntal før 2023, ikke det mindre rene moderselskabsalternativ
  der også findes i nogle af de indberetninger) for konsistens med
  hvordan `parent_only`-fallbacken ovenfor håndteres for andre klubber.
- `AverageNumberOfEmployees`-metoden er ikke altid stabil år for år
  inden for en klubs egne indberetninger (den kan f.eks. inkludere
  kamp-dags-/deltidspersonale eller ikke) — tag spring med et gran
  salt.
- Pengestrømsopgørelsestal (`cash_flow`-kategorien) er ikke
  tilgængelige for alle klubber: dansk lov (årsregnskabsloven §86(4))
  lader et datterselskab udelade sin egen pengestrømsopgørelse hvis
  den er inkluderet i et moderselskabs konsoliderede opgørelse (f.eks.
  FCK, konsolideret ind i PARKEN Sport & Entertainment A/S) — det er
  en lovlig undtagelse, ikke manglende data. Verificeret at
  `cash_flow_operating + investing + financing ==
  net_change_in_cash` for hver klub-periode hvor alle fire findes.
- Balanceposter er "instant"-tal (en snapshot-dato), så deres rækker
  har en tom `period_start` og kun `period_end` sat - det er
  forventet, ikke manglende data.
- Dansk GAAP-indberettere rapporterer `provisions` som en sektion
  separat fra `total_liabilities` (dens navn udelukker ligefrem
  hensættelser), så balanceidentiteten der er
  `total_equity + total_liabilities + provisions == total_assets`.
  IFRS-indberetteres `Liabilities`-tal inkluderer allerede
  hensættelser, så for dem gælder
  `total_equity + total_liabilities == total_assets` direkte.
  Verificeret at holde (med afrunding) for hver klub-periode i
  outputtet.
- Nogle indberetninger tagger brutto omkostnings-/udgiftslinjer (løn,
  pension, afskrivninger, finansielle omkostninger, ...) med negativt
  fortegn - en inkonsistens hos den der har udarbejdet
  indberetningen/softwaren, ikke et ægte regnskabsresultat: bekræftet
  ved at sammenligne Brøndbys egen 2019-indberetning (`FinanceCosts` =
  -4.148.000) med dens 2020-indberetnings sammenligningstal for samme
  fiscal_year (+4.148.000). `ALWAYS_POSITIVE_CODES` i
  `taxonomy_map.py` lister de brutto omkostnings-/udgiftsbegreber
  dette normaliseres for (altid `abs(value)`); ægte tveæggede begreber
  - `tax_expense` (kan være en skattefordel), `income_from_investments`
  (kan være et tab), `total_equity` (kan være negativ pga. akkumuleret
  underskud), nettoresultat-linjer - er bevidst ladet urørt.
- Data går tilbage til 2011-2012 for nogle klubber (ældre dansk
  GAAP-taksonomiversioner, f.eks.
  `entryDanishGAAPBalanceSheetAccountForm...20130401.xsd`) uden at det
  kræver nogen mapningsændringer - udtrækket matcher kun på XBRL-
  elementernes lokale navne, ikke den refererede skemaversion, så det
  er naturligt tolerant mod ældre taksonomigenerationer, så længe
  begrebsnavnene selv ikke er ændret.

## Indlæsning i SQL

DDL til PostgreSQL, MS SQL Server og Db2 findes under `ddl/`, alle med
én samlet `income_statement`-tabel der matcher CSV-kolonnerne
(load-instruktioner, inklusive en Db2/Linux- og en Linux-vs-Windows
MS SQL Server-encoding-fælde for de danske æøå, er dokumenteret i
toppen af hver fil).

Klar-til-udfyldning load-scripts findes under `load/` som
`*.sh.example`-skabeloner (`load_postgres.sh.example`,
`load_mssql.sh.example`, `load_db2.sh.example`) - kopiér en for at
fjerne `.example`-endelsen (f.eks.
`cp load_db2.sh.example load_db2.sh`), udfyld placeholder-
host/database/bruger/adgangskode i toppen, og kør den: den opretter
tabellerne, indlæser `output/income_statement.csv`, og genopbygger
Kimball-stjerneskemaet i én omgang, og er sikker at genkøre (rydder og
genindlæser hver gang). Den udfyldte kopi (uden `.example`) er
gitignored, så dine adgangskoder aldrig ender med at blive committed.
MS SQL Server-scriptet stopper midtvejs og ber dig kopiere en
konverteret CSV over på serverens eget filsystem, da `BULK INSERT`
læser server-side snarere end fra den maskine der kører scriptet.
Alle tre er kørt fuldt igennem (to gange hver, for at tjekke at
genkørsel er en no-op) mod engangs-Postgres/SQL Server/Db2-containere.

## Kimball-stjerneskema (rapporteringslaget)

Hver `ddl/*.sql`-fil opretter også et `mart`-skema og en
`build_kimball_star()`-lagret procedure, der genopbygger det fra
`income_statement`:

- **`dim_club`** — én række pr. klub (kode, visningsnavn, CVR).
- **`dim_time`** — én række pr. distinkt regnskabsperiode (start, slut,
  fiscal year, og `period_type`: `instant` for balance-snapshots vs.
  `duration` for alt andet).
- **`dim_account`** — én række pr. kanonisk regnskabslinje (kode,
  dansk/engelsk betegnelse, `category`, `unit_type`). Dette er en
  tredje dimension udover det efterspurgte klub/tid-par, tilføjet med
  vilje: det er det almindelige Kimball-mønster for regnskabs-/
  hovedbogs-faktatabeller (Kimballs eget "General Ledger"-design
  bruger Account + Organization + Period-dimensioner og én
  Amount-fakta) — uden den har "kør en rapport på løn" ingen pæn plads
  at hægte sig på, og hver ny regnskabslinje tilføjet til
  `taxonomy_map.py` ville ellers kræve en matchende ny kolonne her.
- **`fact_financials`** — én række pr. (klub, periode, konto) med
  beløbet, der refererer til de tre dimensioner ovenfor.
  Pengestrømsopgørelsen viste sig slet ikke at være et problem for
  denne model: det er en `duration`-fakta ligesom resultatopgørelsen,
  bare en anden `category`-værdi i `dim_account`.

Kør den med (PostgreSQL) `CALL mart.build_kimball_star();`,
(MS SQL Server) `EXEC mart.build_kimball_star;`, eller (Db2)
`CALL mart.build_kimball_star()`. Det er en fuld genopbygning hver
gang (rydder og genindlæser `mart.*` fra det aktuelle
`income_statement`-indhold), så det er altid sikkert at genkøre efter
genindlæsning af CSV'en - på samme måde som `income_statement` selv
altid genindlæses fuldt.

### CSV-spejl (ingen database nødvendig)

`extract_xbrl.py` skriver også de samme fire tabeller direkte til
`output/` som CSV'er (`dim_club.csv`, `dim_time.csv`, `dim_account.csv`,
`fact_financials.csv`) — nyttigt til at pege Power BI/Excel direkte på
filer i stedet for en database. De er:
- **semikolon-separerede**, med header-række først, og
- bruger **komma som decimalseparator** (f.eks. `466559000,00`) —

den almindelige danske/europæiske Excel-konvention, så de åbner
korrekt uden manuel importkonfiguration. (`income_statement.csv` selv
er uændret: komma-separeret, punktum-decimal, da SQL-load-
scripts/DDL'en allerede forventer det format.)

Surrogatnøgler tildeles på nøjagtig samme måde som i
`build_kimball_star()` (sorteret efter naturlig nøgle, 1..N), så f.eks.
`dim_account.csv`'s `account_key` for `wages_and_salaries` altid er
samme nummer som `mart.dim_account`'s i hvilken database du nu har
indlæst den i — verificeret til at matche efter denne ændring
(Postgres testet fuldt igennem; algoritmen er identisk i alle tre
DDL-filer og Python-koden, så dette er ikke dialekt-specifikt).

Alle tre versioner er bygget og verificeret fuldt igennem mod rigtige
motorer (Postgres 16, SQL Server 2022, Db2 12.1, via engangs-
containere): rækkeantal og hvert enkelt beløb i `fact_financials` er
tjekket til at matche `income_statement` nøjagtigt, og genkørsel af
hvert script/procedure to gange i træk er bekræftet at være en no-op
(ingen dubletter, ingen fejl).

**Surrogatnøgler er stabile hen over genopbygninger** (f.eks.
`dim_account.account_key` for `wages_and_salaries` er altid samme
nummer, kørsel efter kørsel, givet samme underliggende data) — de
tildeles eksplicit via `ROW_NUMBER()` snarere end en
`IDENTITY`/auto-increment-kolonne. Dette betyder noget hvis noget
eksternt refererer direkte til den numeriske nøgle (f.eks. en SSAS-
kubes dimensionsbehandling): en `DELETE` + genindsæt-cyklus nulstiller
ikke en `IDENTITY`-tæller, og - bekræftet specifikt på SQL Server - en
database er ikke engang garanteret at tildele `IDENTITY`-værdier i
rækkefølgen af en `INSERT...SELECT`'s `ORDER BY` (den omfordelte
stille og roligt hver nøgle ved en anden, identisk genopbygning før
denne fix). Foretræk at joine/filtrere på den naturlige nøgle
(`item_code`, `club_code`) over surrogat-heltallet hvor det er
praktisk, uanset.


## Tilblivelse af dette fancy repo ::

Koden er primært skrevet af Claude (Anthropic). Valg
 af datakilder, datamodel og kontrol af tallene mod de 
offentliggjorte årsrapporter er eget arbejde.
