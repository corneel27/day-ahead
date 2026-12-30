# **刀 Day Ahead Optimizer**
# Installatie en instellingen<br>

## Inhoudsopgave  
[Installatie](#installatie)<br> 
[DAO starten](#dao-eerste-keer-starten)<br>
[Instellingen](#instellingen)<br>
[Dashboard](#dashboard) <br>
[Configuratie](#configuratie) <br>
[CO2 emissie](#co2-emissie) <br>
[Api](#api) <br>
[Terminal](#terminal)

**Opmerking**: De verwijzingen in bovenstaand menu en ook verwijzingen naar plaatjes werken niet in de documentatie pagina van de 
add-on. Wil je de documentatie goed lezen open dan een extra tab in je browser met deze verwijzing:
https://github.com/corneel27/day-ahead/blob/main/dao/DOCS.md


*****************************************

## Documentatie 
Let op!! In de loop van 2025 is begonnen met het verhuizen en actualiseren van de documentatie vanaf DOCS.md
naar de wiki-pagina's op github: https://github.com/corneel27/day-ahead/wiki
Gebruik de Wiki voor de meest actuele informatie


## Installatie
De add-on wordt geinstalleerd als een community add-on voor Home Assistant.
Je installeert de add-on als volgt:
In Home Assistant kies je in de zijbalk voor "Instellingen" (Settings), 
daarna voor de optie "Add-ons".
Je kiest met de knop rechtsonder voor "Add-on shop".
In het "drie puntjes menu" rechtsboven kies je voor "Repositories".
Dan krijg je een pop-up waarin je o.a Github repositories kunt toevoegen.
Vul daar  `https://github.com/corneel27/day-ahead/` in en klik op "Toevoegen" (Add).
Na ca 10 seconden staat de add-on in de lijst en kun je de "Beheer de add-onrepositories" dialoog sluiten.
Als je nu je pagina ververst (met F5) staat de nieuw add-on in het overzicht (onder de officiele add-ons).
Klik op de nieuwe add-on en je krijgt het informatie-scherm te zien.

Klik op "Installeer" en wacht enkele minuten (deze tijd is afhankelijk van de snelheid van je processor).
Als de add-on met succes is geinstalleerd krijg je het volgende scherm:
 ![img_start.png](./images/img_start.png) <br />
Dat is de informatie-pagina van de add-on.
Je hebt bovenin 4 menu-opties:<br>
**Informatie**: Hiermee ga je naar de informatiepagina <br>
**Documentatie**: Hiermee krijg je deze documentatie te zien <br>
**Configuratie**: Hiermee kun je de netwerk-poort van het dashboard wijzigen <br>
**Logboek**: Hiermee krijg toegang tot de logging van de add-on. Handig om te zien wat er fout gaat als iets niet lukt.<br>

Als je klikt op **Toon in zijbalk** kun je altijd makkelijk bij het dashboard van de 
add-on kunt komen. Je kunt ook bij het dashboard komen via de knop **Open web-ui** 
op het informatiescherm van de add-on.

# DAO eerste keer starten
Klik op **Starten** om de add-on te starten. Je moet nu het dashboard kunnen benaderen via de zijbalk 
of via de knop **Open web-ui**. 
De addon opent het dashboard/web-gui op poort 5000:<br>
 ![home_1.png](./images/home_1.png) <br>
Het kan zijn dat die 
poort op jouw machine in gebruik is door een ander proces. 
Je kunt dan onder de menu-optie **Configuratie** een andere poort instellen 
die wel vrij is
Als je geen dashboard te zien krijgt is er iets fout gegaan.
Kijk op de informatie pagina bij **Logboek** (klik eventueel op vernieuw).
De eerste keer heb je grote kans op veel foutmeldingen omdat veel 
instellingen nog niet goed staan.

## Instellingen
Als je toegang hebt tot het dashboard moet je via het dashboard de 
belangrijkste instellingen eerst goed zetten, zodat alles goed gaat werken.<br>
Open **Admin → Config UI (beta)** om de instellingen in een formulier te wijzigen.
Via **Admin → Config** kun je `options.yaml` rechtstreeks bewerken. De editor valideert de configuratie bij het opslaan.

### **Toegang tot homeassistant**
Als je de add-on via Home Assistant installeert hoeft hier niets ingesteld 
  te worden. Gebruik `homeassistant: {}` als je daar verder geen instellingen hebt.<br>

### **Toegang tot de database van homeassistant**
De database van Home Assistant wordt door DAO alleen gebruikt om er data 
  uit te lezen voor berekeningen en voor rapportages. Er zullen door DAO 
  geen data in worden weggeschreven.<br>
Er zijn drie mogelijke enginess om te verbinden met de db van Home 
  Assistant. Een en ander is afhankelijk van wat je in Home Assistant hebt 
  ingesteld:
* **SQLite**
    ```yaml
    homeassistant:
      db:
        engine: sqlite
        database: home-assistant_v2.db
        db_path: /homeassistant
    ```
* **MySQL/MariaDB** via een Home Assistant-add-on, met `homeassistant` als database en gebruiker.
    ```yaml
    homeassistant:
      db:
        engine: mysql
        port: 3306
        database: homeassistant
        username: homeassistant
        password: '!secret db_ha_password'
    ```
* **PostgreSQL** met een externe database.
    ```yaml
    homeassistant:
      db:
        engine: postgresql
        server: localhost
        port: 5432
        database: homeassistant
        username: homeassistant
        password: '!secret db_ha_password'
    ```

`'!secret db_ha_password'` verwijst naar `db_ha_password` in `secrets.yaml`.

Meer informatie staat in het [overzicht van de Home Assistant-database](../SETTINGS.md#hadatabaseconfig).
  
### **Toegang tot de database van day ahead optimizer**
DAO heeft zijn eigen database om alle benodigde data in op te slaan en om 
  mee te rekenen. DAO onderhoudt zelf deze database.<br>
Ook hier heb je de keuze uit drie engines: dezelfde die je ook 
  toegang geven tot de database van Home Assistant.<br>
Je kunt (zeker als je begint) het beste dezelfde engine voor DAO gebruiken 
  als de engine die jouw Home Assistant gebruikt.
Voor de volledigheid geeft ik voor de drie mogelijke engines de "default" 
  instellingen:<br>
* **SQLite**
  ```yaml
  dao:
    db:
      engine: sqlite
      db_path: ../data
  ```
* **MySQL/MariaDB**
  ```yaml
  dao:
    db:
      engine: mysql
      database: day_ahead
      username: day_ahead
      password: '!secret db_da_password'
  ```
* **PostgreSQL**
  ```yaml
  dao:
    db:
      engine: postgresql
      server: localhost
      port: 5432
      database: day_ahead
      username: day_ahead
      password: '!secret db_da_password'
  ```
  
    **Opgelet**: Zorg dat de postgres database timezone gelijk is aan de timezone waarin je leeft. 
    Je kunt dit checken door in te loggen op je server en de day_ahead database en dan het volgende commando te geven<br>
`SHOW TIMEZONE;`<br>
Je kunt de timezone eventueel aanpassen met het volgende commando:<br>
`ALTER DATABASE <database naam> SET TIMEZONE TO "<timezone>";` <br>
Je vervangt `<database naam>` door de naam die je hebt ingevuld bij "database" en `<timezone>` door je eigen tijdzone bijvoorbeeld Europe/Amsterdam.


Meer informatie staat in het [overzicht van de DAO-database](../SETTINGS.md#databaseconfig).

Als je alles goed hebt ingevuld gaat je weer terug naar het 
Informatiescherm van de add-on en klik op "Herstarten",
zodat alle instellingen worden overgenomen.<br>
Controleer via het Logboek op de informatiepagina of je geen foutmeldingen krijgt tijdens het herstarten.
 Als alles goed is gegaan moet onderaan in (aan het einde van) de logging 
staan (klik evt op "Vernieuwen"):

```
=> directory dao_data exist
=> /root/dao/data doesn't exist, made
=> /root/dao/webserver/app/static/data exist
info:root:Table "variabel" met inhoud gecreeerd.
info:root:Table "values" gecreeerd.
info:root:Table "prognoses" gecreeerd.
info:root:Table "variabel" geupdated.
Setting up watches.
Watches established.
[2024-09-04 12:34:41 +0200] [11] [INFO] Starting gunicorn 21.2.0
[2024-09-04 12:34:41 +0200] [11] [INFO] Listening at: http://0.0.0.0:5000 (11)
[2024-09-04 12:34:41 +0200] [11] [INFO] Using worker: sync
[2024-09-04 12:34:41 +0200] [15] [INFO] Booting worker with pid: 15
[2024-09-04 12:34:41 +0200] [16] [INFO] Booting worker with pid: 16
```
   Voordat het programma kan gaan rekenen moet je eerst een aantal data 
   verzamelen met name van meteogegevens, dynamische uurprijzen en je 
   basisverbruik
### **Meteogegevens**<br>
In Nederland worden te gebruiken meteogegevens ter beschikking gesteld door 
  het bedrijf Meteoserver. Hiervoor heb je een key nodig. Je genereert deze 
  key (token) als volgt:<br> 
* ga naar de website van meteoserver: https://meteoserver.nl/login.php 
* registreer je als gebruiker (onthoudt je inlogcode en je wachtwoord)
* daarna klik je op Account, tabje "API Beheer" en je ziet je key staan<br>
  Opmerking: je kunt gratis maximaal 500 dataverzoeken per maand doen, we 
    doen er maar maximaal 8 per dag = max 248 per maand.
* In `options.yaml` verwijst `meteo.api_key` naar `'!secret meteoserver-key'`.
* Open **Admin → Secrets** en vul in `secrets.yaml` de sleutel in als `meteoserver-key: "<api key>"`.
* Klik op het vinkje om je aanpassing op te slaan.
* Om te testen of het geheel werkt: selecteer in het dashboard het 
    Run-menu:<br>
   ![meteo_1.png](./images/meteo_1.png) <br />
* Na ca 30 seconden wordt - als het goed gaat - de logging van deze 
    operatie getoond: <br>
   ![meteo_2.png](./images/meteo_2.png) <br />
<br>

Je kunt desgewenst nog een twee zaken aanpassen:
* **meteo-model** <br>
Met de instelling `meteo.model` kun je het meteodata-model kiezen waarmee de op te halen data worden gegenereerd.
Er zijn twee modellen:<br>
  * **harmonie**: voorspelt maximaal 40 uur vooruit en berekent data voor ieder grid van 1 x 1 km (fijnmazig)
  * **gfs**: voorspelt tot minimaal 96 uur vooruit en berekent data voor een grid van 10 x 10 km (grofmazig)<br>
  
  Deze instelling is optioneel. Als je niets instelt wordt "harmonie" als model gekozen.<br>
  De laatste is het best bruikbaar voor gebruikers die via een api een langere termijn voorspelling willen van hun pv-productie.
* **ophaalpogingen**<br>
    Met de instelling `meteo.attempts` kun je het aantal maximaal aantal pogingen instellingen die DAO doet om meteodata binnen te krijgen.<br>
    Ook deze instelling is optioneel. Als je niets instelt worden er maximaal 2 ophaalpogingen per keer gedaan.
### **Dynamische uurprijzen**<br>
Onder `prices.source_day_ahead` kies je de bron voor day-aheadprijzen.
Met `prices.tariffs` leg je per ingangsdatum de tarieven voor afname en teruglevering vast.
Zie [de prijsinstellingen](#prices) voor een voorbeeld.

  We kunnen dit onderdeel ook weer testen via het Run-menu van het dashboard:
  ![prices_2.png](./images/prices_2.png) <br>
    Daar is nu eerst een vanaf datum ingevuld, maar deze kun je leeg laten. 
  In dat geval zal voor 12 uur de data van vandaag worden opgehaald en 
  vanaf uur zullen de data van morgen worden opgehaald (als ze beschikbaar 
  zijn).<br>
  Dit resulteert dan (als alles goed gaat) in de volgende logging:<br>
  ![prices_3.png](./images/prices_3.png) <br>

### **Basisverbruik**<br>
Tenslotte heeft het programma je basisverbruik (=baseload) nodig. Je basisverbruik is 
  het verbruik van je woning voor 24 uur voor alle onderdelen die niet door 
  het programma kunnen worden gestuurd, zoals lampen, koelkast, koken, servers, 
  routers, vijver(s), aquarium enz.<br>
Voor een woning met weinig extra verbruikers ziet het basisverbruik 
  (=baseload) met 24 waarden (voor elk uur van de dag een, te beginnen met 
  het uur van 0:00 tot 1:00) er ongeveer zo uit:

```yaml
baseload:
  fixed: [0.14, 0.38, 0.26, 0.42, 0.15, 0.12, 0.13, 0.18, 0.23, 0.31, 0.32, 0.31,
          0.26, 0.23, 0.26, 0.21, 0.21, 0.54, 0.26, 0.26, 0.22, 0.19, 0.18, 0.16]
```

Je kunt deze getallen aanpassen, zodat ze ongeveer overeenkomen met jouw 
basisverbruik.<br>
  In de documentatie verderop zul je nog een methode vinden waarmee je na 
  ca 6 weken gebruik van het programma de baseload door het programma 
  zelf kunt laten berekenenen en dan ook nog verschillend per dag van de 
  week.  

### **Rekenen**
Als je de meteovoorspellingen met succes hebt opgehaald en ook de day-ahead 
prijzen van vandaag en vanaf 13:00 uur ook die van morgen dan kunnen we gaan 
rekenen.<br>
Ga naar het Run menu en klik op **Optimaliseringsberekening met debug**:<br>
 ![calc_1.png](./images/calc_1.png) <br>
Na enkele seconden krijg je een logging van de berekening te zien:<br>
 ![calc_2.png](./images/calc_2.png) <br>
Omdat we nog geen verplaatsbare verbruikers, een thuisaccu of elektrische auto's hebben 
gedefinieerd zal het programma geen "winst" berekenen.
Je kunt via het Home-menu de grafiek van de berekening oproepen en daar kun je ook de logging opnieuw 
bekijken:
 ![calc_3.png](./images/calc_3.png) <br>
Als dat allemaal goed is gegaan kun je ook de **Optimaliseringsberekening zonder debug** doen.
Die zal - als het goed is - dezelfde resultaten laten zien. Toch verschilt deze berekening op twee 
essentiele onderdelen van de berekening met debug:
1. Alle berekende prognoses worden opgeslagen in de database en zijn beschikbaar voor de rapportage 
mogelijkheden van het programma
2. De berekende setpoints en/ofschakelaars voor het eerste uur worden doorgezet naar de daarvoor 
gedefinieerde en geconfigureerde entiteiten in HA, zodat je daadwerkelijke verbruik cq teruglevering ook wordt 
aangepast.<br>


### **Scheduler**
Dan wordt het nu tijd om de scheduler (=takenplanner) te activeren.
Onder `scheduler.schedule` staan de taken die DAO automatisch uitvoert.

```yaml
scheduler:
  active: true
  schedule:
    - {time: '0355', action: get_meteo_data}
    - {time: '0955', action: get_meteo_data}
    - {time: '1555', action: get_meteo_data}
    - {time: '2155', action: get_meteo_data}
    - {time: '1255', action: get_day_ahead_prices}
    - {time: '1355', action: get_day_ahead_prices}
    - {time: '1455', action: get_day_ahead_prices}
    - {time: '1554', action: get_day_ahead_prices}
    - {time: '1655', action: get_day_ahead_prices}
    - {time: 'xx00', action: calc_optimum}
    - {time: '2359', action: clean_data}
```

Met `scheduler.active: true` zet je de scheduler aan. Dit is ook de standaardwaarde.

Hiermee zorg je ervoor dat:
- Vier keer per dag verse meteodata worden opgehaald 
- Vanaf 12:55 de day-ahead prijzen worden opgehaald. Mocht dat om 12:55 niet lukken dan worden in de navolgende uren 
nieuwe pogingen gedaan.
- Ieder uur een optimale verdeling van je verbruik en productie (teruglevering) berekend.<br>

Als je na opslaan van deze instellingen een uur wacht zul je zien dat de betreffende bewerkingen/berekeningen zijn uitgevoerd. 
Meer gedetailleerde uitleg over de werking van de scheduler en het opnemen van andere bewerkingen in de scheduler 
vind je bij [Scheduler](#scheduler-instellingen).


Als dit allemaal goed is gegaan kun je beginnen met (verplaatsbare) verbruikers en producenten zoals
een thuisaccu, je zonnepanelen, elektrische auto('s) enz te configureren. Het advies is: 
werk stap voor stap. Eerst een onderdeel goed definieren en testen en als dat onderdeel allemaal 
goed werkt het volgende onderdeel.
Het beste kun je de volgende volgorde aanhouden (maar hoeft niet): <br>
- zonnepanelen die invoeden op 230V (dus nog geen hybride omvormer(s), als je meer sets/omvormers hebt per set
- thuisaccu
- thuisaccu met hybride omvormer(s)
- elektrische auto('s), een voor een
- warmtepomp
- boiler
- huishoudelijke apparatuur, zoals vaatwasser, wasmachine, wasdroger (een voor een)

Je kunt het geheel geleidelijk opbouwen, testen en in productie nemen.

Per onderdeel stel ik de volgende werkwijze voor:
- lees eerst de documentatie met alle configuratiemogelijkheden goed door (RTFM)
- kopieer de betreffende instellingen uit `options_example.yaml` naar jouw instellingen.
  Let daarbij op het volgende: 
  - Van de warmtepomp en de boiler kun je er maar een hebben. <br>
    Door de instelling `heating.heater_present: true` of `boiler.boiler_present: true` activeer je de warmtepomp of boiler
  - Voor onderdelen zoals `solar`, `battery` en `electric_vehicle` gebruik je een lijst. Met `solar: []` geef je aan dat er geen zonnepanelen zijn. Voeg voor elke installatie een item toe.

    ```yaml
    solar:
      - name: pv woning
        entity_pv_switch: input_boolean.pv_woning_aan_uit
        tilt: 35
        azimuth: 185
        capacity: 4.2
        yield_factor: 0.010
      - name: pv garage
        entity_pv_switch: input_boolean.pv_garage_aan_uit
        tilt: 45
        azimuth: 185
        capacity: 1.8
        yield_factor: 0.005
    ```

    Gebruik `strings` als een installatie meerdere strings heeft. Zie [solar](#solar).

---

---

## Dashboard

### Dashboard benaderen
Het programma wordt geleverd met een webserver die je als een dashboard voor de aansturing van de addon en voor diverse rapportages kunt benaderen.
Je kunt het dashboard op drie manieren benaderen:
* Via het informatiescherm van de add-on en dan de knop **Open web-ui**
* Via de zijbalk in Home Assistant (als je dat hebt ingesteld)
* Via je browser:
* Je benadert de webserver/het dashboard met een browser als volgt:<br>
  * ```http://<ip-adres>:<ip-poort>/```, waarbij je voor:<br />
  * ```<ip-adres>``` het ip-adres invult van ja HA machine waarop ook de webserver draait<br>
  * ```<ip-poort``` het poortnummer invult waarop je de webserver kunt bereiken (zie verder).<br/>

Bijvoorbeeld : ```http://192.168.178.36:5000/```

De poort van de webserver staat in `options.yaml` onder `dao.dashboard_port` en is standaard 5000.

### Dashboard menu
Het hoofdmenu van het dashboard bevat de volgende onderdelen.
  ![img_5.png](./images/img_5.png) <br />

- Home
- Run
- Reports
- Savings
- Admin

**Home**<br/>
Deze webpagina komt ook naar voren als je de webserver via je browser 
benadert: <br />
  ![Img_6.png](./images/Img_6.png) <br />
Daarin toont zich een submenu met daarin de informatie die je met submenu selecteert:
Het submenu geeft links de keuze de keuze uit (voorlopig twee **onderwerpen**):
 - grid (deze is nu actief, dat wordt aangegeven met de kleur rood)
 - accu1 (de naam van je accu), helaas werkt dit nog niet <br />

In het midden van het submenu kun je kiezen **hoe** je de gevraagde informatie wil zien:
 - grafiek (nu actief)
 - tabel <br />

Rechts kun je bladeren door de aangeboden informatie:
- **|<** de oudste aanwezige grafiek/tabel
- **<** de vorige
- **>** de volgende
- **>|** de nieuwste, meest recente grafiek/tabel
- ![delete.png](./images/delete.png) met de afvalbak kun je de aangeboden informatie verwijderen

**Run**<br/>
![Img_8.png](./images/Img_8.png) <br />
Via deze menu-optie kun je alle mogelijke berekeningen en bewerkingen van het programma activeren 
(zie ook het begin van deze handleiding). <br/>
Je activeert een bewerking door deze aan te klikken.<br/>
Je krijgt direct een bevestiging dat de betreffende berekening/bewerking wordt uitgevoerd.<br/>
Na 10 tot 15 seconden komt het log-bestand van de bewerking/berekening in beeld.
Wil je het grafische resultaat van een optimaliseringsberekening zien klik dan op "Home",
Je krijgt dan de laatste berekende grafiek in beeld.

Bij het ophalen van day ahead prijzen kun je twee datums invullen (formaat jjjj-mm-dd).
Laat je deze velden leeg dan zullen de prijzen van vandaag (als je de actie voor 12 uur uitvoert) of morgen (na 12 uur) worden opgehaald.
Vul je alleen "prijzen vanaf" in dan zal vanaf die dag tot vandaag de prijzen worden opgehaald. Behalve bij nordpool,
die kan maar gegevens van een etmaal tegelijk ophoesten en dus alleen van de dag die je invult bij "prijzen vanaf".  
Controleer de getoonde logging of alles gaat zoals je het verwacht.
Als je bijvoorbeeld van een periode terug de prijzen wilt ophalen, krijg je dit scherm: 
![img_8a.png](./images/img_8a.png)

**Reports**<br/>
![Img_7.png](./images/Img_7.png) <br />
Dit onderdeel is nog in ontwikkeling, maar biedt nu al veel mogelijkheden.<br/>
Er zijn twee rapportmogelijkheden:
- **grid** Hiermee krijg je inzicht in je energieverbruik, maar ook je productie (teruglevering) aan je leverancier
maar ook je kosten, opbrengsten, nettokosten en het (gemiddelde) tarief dat je daarvoor hebt betaald of teruggekregen.
- **balans** Dit geeft een tabel/grafiek met de energiebalans van je aansluiting.<br>
 Wat komt er binnen: inkoop (verbruik), zonne-energie, productie (ontladen) van je thuisbatterij. <br>
 Wat gaat er uit: teruglevering(productie), warmtepomp, boiler, laden van je batterij, basisverbruik (baseload).<br>
 **Opmerking** Dit onderdeel werkt alleen goed als je van alle bovengenoemde energiestromen in HA het verbruik registreert in
 het energiedashboard van Home Assistant en je de betrokken entiteiten hebt ingevuld
 bij de instellingen bij onderdeel "report"

Bij beide onderwerpen kun je kiezen uit twee weergaven:
- grafiek, het grafische deel werkt nu nog basaal, maar wordt ook nog verder uitgewerkt.
- tabel

In het pull-down menu kun je de periode kiezen waarvan je een rapport wil zien.
Je hebt de keuze uit de volgende perioden:
* vandaag _*_ <br/>
* vandaag en morgen (alleen zinvol na 13:00 uur) _*_ <br/>
* gisteren <br/>
* deze week _*_ <br/>
* vorige week <br/>
* deze maand _*_ <br/>
* vorige maand <br/>
* dit jaar _*_ <br/>
* vorig jaar <br/>
* dit contractjaar _*_ <br/>
* 365 dagen

Bij de perioden met een _*_ hebben je de optie "met prognose".
Als je die aanvinkt wordt een rapportage berekend inclusief de resultaten van de laatst uitgevoerde optimaliseringsberekening.
Dit geldt zowel voor de tabel als de grafiek. In de toekomst zullen in de grafiek de "prognose waarden" iets afwijkend worden getoond.

**Savings**<br/>
Hiermee bereken en rapporteer je je besparingen die je realiseert door de inzet van je thuisbatterij(en) op de volgende onderdelen:
* **verbruik**<br/>
Je verbruik zal altijd groter worden door de inzet van je batterij, omdat deze altijd een rendement onder de 100% zal hebben. Dus je realiseert op je verbruik meestal een negatieve besparing (dus een toename).
* **kosten**<br/>
Als je je baterij goed inzet met de strategie "minimaliseer kosten" zul je dus financiele besparingen
realiseren. Diekun je dusmet deze rapportage zichtbaar maken.
In tabelvorm:
 ![saving_cost_table.png](./images/saving_cost_table.png) <br />
In grafiekvorm:
 ![saving_cost_graph.png](./images/saving_cost_graph.png) <br />

* **CO2**<br>
Het inzetten van je batterij met beide strategieen zal meestal ook betekenen dat teruglevert bij een groot aandeel fossiel in de opwekking van elektriciteit
en gebruik van elektriciteit uit het net bij een laag aandeel fossiel in de elektriciteitsmix.
Met deze rapportage maak je deze besparing zichtbaar.

**Admin**

- **Config UI (beta)** opent het formulier voor configuratieversie 3. Als het bestand fouten bevat, opent DAO de teksteditor.
- **Config** opent de teksteditor voor `options.yaml`.
- **Secrets** opent de editor voor `secrets.yaml`.

---

## Configuratie

Bij de eerste installatie kopieert de add-on `options_start.yaml` naar `options.yaml` en `secrets_vb.yaml` naar `secrets.yaml`. Pas deze bestanden aan voor jouw installatie.

Bij het starten zet DAO oudere instellingen automatisch om naar configuratieversie 3. DAO bewaart een kopie van het oorspronkelijke bestand, bijvoorbeeld `options_v2.json`. Voor een JSON-bestand maakt DAO een YAML-bestand aan. Instellingen die bij de migratie buiten gebruik raken, kunnen als commentaar onderaan het YAML-bestand staan. Gebruik voor nieuwe instellingen sleutels met underscores, zoals `electric_vehicle`.

Zet verwijzingen zoals `'!secret db_ha_password'` tussen aanhalingstekens in `options.yaml`. Sla de bijbehorende waarde onder de sleutel `db_ha_password` op in `secrets.yaml`.
Zet ook wachtwoorden die op getallen of booleans lijken tussen aanhalingstekens, zodat YAML ze als tekst leest.
De bestanden staan in `/config/dao_data` en zijn ook bereikbaar via Samba.<br>
Er zijn twee manieren om bestanden aan te passen:
* als je de HA-add-on Samba hebt geinstalleerd, krijg je met je bestandenbladeraar (bij Windows is dat de Explorer, bij Mac Finder) 
toegang o.a. tot de folder `/add-on_configs/xxx_day_ahead_opt` van je Home Assistant machine. 
In de submap `dao_data` staan de genoemde configuratie bestanden. Je kunt dan met je eigen teksteditor (bijv notepad) de bestanden aanpassen.<br>
 Let op gebruik geen Word of iets dergelijks, want die plaatsen opmaak codes in de tekst.<br>
* Open **Admin → Config UI (beta)**, **Admin → Config** of **Admin → Secrets** in het dashboard.

Als je twijfelt hoe je iets moet invullen:
* Bekijk het [voorbeeldbestand options_example.yaml](data/options_example.yaml).
* stel een vraag op github onderdeel `Discussions`

Hieronder staat voor de verschillende onderdelen van options.yaml uitgelegd welke informatie dient te worden ingevuld.
Ga je hier voor de eerste keer mee aan gang volg dan de volgende aanpak:
* vul eerst de meest noodzakelijke informatie in: 
    * `homeassistant` en `homeassistant.db`
    * `dao.db`
    * `meteo`
    * `prices`
    * `baseload.fixed` (gebruik tijdelijk het voorbeeld als je basisverbruik nog onbekend is)
* Laat `dao.graphics`, `dao.dashboard_port`, `optimize.strategy` en `notifications` op de standaardwaarden. Controleer of `grid.max_power` past bij jouw aansluiting.
* Laat `boiler`, `heating` en `tibber` weg totdat je die nodig hebt. Begin met lege lijsten voor `battery`, `solar` en `electric_vehicle`. Laat de voorbeeldplanning onder `scheduler` staan.
* Kijk nu of de add-on wil opstarten, kijk na ca 10 seconden naar de logging en probeer
in je browser het dashboard van de add-on te bereiken: `http://<ipadres van homeassistant>:5000`
* Als dit allemaal werkt kun je een verbruiksonderdeel invullen waarmee het programma het verbruik kan "schuiven".
Als je dit hebt ingevuld laat dan het programma via het menu van het dashboard rekenen:<br> 
\Run\Optimaliseringsberekening met debug. Dit duurt een aantal seconden. Inspecteer het resultaat en pas
desgewenst je instelling aan. Ben je tevreden: vul een volgende gebruiker en je solar data in en ga zo verder.

### **Overzicht van alle instellingen**
De [V3-instellingenreferentie](../SETTINGS.md) bevat alle sleutels, types en standaardwaarden. Bij installatie als Home Assistant-add-on verzorgt de Supervisor de API-verbinding. Stel zo nodig de database in onder `homeassistant.db`.

#### Flex setting
Een flexibele instelling accepteert een vaste waarde of de ID van een Home Assistant-entiteit. Bij een entiteit haalt DAO de actuele waarde op. Voorbeelden zijn `optimize.strategy`, `optimize.max_gap`, `optimize.consumption_weight`, `battery[].optimal_lower_level` en `boiler.heating_allowed_below`. De [instellingenreferentie](../SETTINGS.md) vermeldt deze velden met een type dat begint met `Flex`.

### **homeassistant**

Bij gebruik als Home Assistant-add-on kun je de standaardverbinding via de Supervisor gebruiken.
Voor een directe verbinding stel je het adres en een langlevend toegangstoken in.

```yaml
homeassistant:
  address: http://homeassistant.local:8123
  hasstoken: '!secret ha_token'
```

Bewaar de waarde van `ha_token` in `secrets.yaml`. Gebruik voor `address` een HTTP(S)-adres met host en eventueel poort.

### **prices**

Kies bij `prices.source_day_ahead` uit `nordpool` (standaard), `entsoe`, `tibber` en `ha`.
Voor ENTSO-E stel je `prices.entsoe_api_key` in. Vraag API-toegang aan bij het [ENTSO-E Transparency Platform](https://transparency.entsoe.eu/) en bewaar de sleutel in `secrets.yaml`.
Voor Tibber stel je `tibber.api_token` in. Voor prijzen uit Home Assistant vul je `prices.ha_epex_spot` in.

`prices.tariffs` bevat minstens één tariefperiode. Geef per periode een ingangsdatum en de tarieven voor afname en teruglevering op. `tax` en `supplier_surcharge` zijn bedragen per kWh exclusief btw. `vat_percentage` is het btw-percentage. Gebruik de waarden uit je eigen contract.

```yaml
prices:
  source_day_ahead: nordpool
  tariffs:
    - from: '2026-01-01'
      consumption:
        tax: 0.09
        supplier_surcharge: 0.02
        vat_percentage: 21
      production:
        tax: 0.09
        supplier_surcharge: 0.02
        vat_percentage: 21
```

Met `prices.last_invoice` stel je de datum van de laatste jaarafrekening of het begin van het contractjaar in. Met `prices.tax_refund` geef je aan of de berekening rekening houdt met saldering.

### **optimize.interval**
Standaard rekent het programma met een 1 uur interval (default settings = "**1hour**")
Als jouw energieleverancier rekent met kwartierprijzen dan kun je het interval op "**15min**" zetten.
Let op de volgende aandachtspunten: 
1. Pas de scheduler aan zodat het programma ook ieder kwartier rekent. Voeg deze taken toe aan de bestaande lijst onder `scheduler.schedule`.

```yaml
- {time: 'xx15', action: calc_optimum}
- {time: 'xx30', action: calc_optimum}
- {time: 'xx45', action: calc_optimum}
```

Let daarbij op dat deze "kwartieren" niet overeenkomen met een andere actie (meteo ophalen).
Het programma kan vooralsnog per minuut maar 1 taak uitvoeren. Pas in dat geval de planning van deze taak aan.

2. Vul bij `prices.source_day_ahead` een providor in die het leveren van kwartierprijzen ondersteunt.
Vooralsnog zijn dat nordpool, tibber (beide getest) en entsoe (niet getest)
3. Haal ("met de hand" via het run menu) de prijzen voor vandaag en na 13:00 voor morgen opnieuw op. Vul de datum van vandaag (en morgen) in bij het "vanaf"-veld.


### **dao.log_level**
De output van het programma wordt opgeslagen in logfiles.
Je kunt zelf bepalen hoe gedetailleerden uitgebreid deze output is:
Daarvoor gebruik je het logging level.
Je kunt kiezen uit vier levels:
- debug: heel gedetailleerd
- info (default): beperkt maar toch nog redelijk wat informatie.
- warning: je krijgt alleen waarschuwingen bij mogelijke fouten in de toekomst
- error: er komt alleen output als er iets fout gaat.<br>

Zet je het level op op info dan krijg je ook alle meldingen van info maar ook die van warning en error.
<br>Als je begint kun je het level het best op debug zetten, maar als alles lekker loopt
kun je het level hoger zetten.

### **baseload**<br> 
De baseload is het basisverbruik van je woning: dus al het verbruik waarop het programma geen invloed heeft.
Deze kan op twee manieren worden verkregen:
* je laat het programma deze berekenen
* je geeft het hier op 

#### baseload berekenen
Als je de baseload door het programma wilt laten berekenen moet je de volgende instellingen meegeven:
* Zet `baseload.calc` op `true` om het basisverbruik te berekenen. De standaardwaarde is `false`.
* `baseload.calc_period_days` is standaard 56.<br>
Hiermee geeft je het aantal dagen op waarover de baseload moet worden berekend
* Bij report (zie hierna) vul je de sensoren waarmee Home Assistant middels een oplopende tellerstand
het verbruik of de productie van alle relevante beinvloedbare gebruikers registeert. 
* Dat zijn dezelfde soort sensoren die je opgeeft bij de configuratie van het energiedashboard van HA.
  * grid consumption
  * grid production
  * battery consumption
  * battery production
  * solar production ac
  * ev consumption
  * wp consumption
  * boiler consumption
  * machine consumption<br>
* In de scheduler (zie hierna) zet je een regel met een commando dat de baseloads iedere dag 
een keer worden geactualiseerd: <br> bijvoorbeeld `{time: '2230', action: calc_baseloads}`
  
**opmerking**:<br>
- Als je iets niet hebt (bijvoorbeeld geen elektrische auto) dan laat je de lijst achter het onderdeel leeg.<br>
 Bijvoorbeeld: `entities_ev_consumption: []`


#### baseload opgeven
Laat `baseload.calc` op de standaardwaarde `false` staan. Vul bij `baseload.fixed` een lijst van 24 waarden in. Dat is voor de 24 uren van een etmaal het basisverbruik van je woning.
Deze bepaal je als volgt:<br>
* neem voor een voldoende lange periode (minimaal een maand) de geregistreerde energiehoeveelheden per uur op de volgende onderdelen:
* inkoop van je aansluiting op het netwerk: inkoop 
* teruglevering van je aansluiting op het netwerk: teruglevering
* het verbruik van je warmtepomp: wp
* het verbruik van je boiler: boiler
* het totale verbruik van je elektrische auto('s): ev
* de totale productie van je zonnepanelen: pv<br>
Als in deze periode ook je batterij al gedraaid heeft:
* de energie naar je batterij: accu_in
* de energie uit je batterij: accu_uit
* de basislast voor ieder uur reken je uit met de volgende formule:<br>
* basislast = inkoop - teruglevering - wp - boiler - ev + pv - accu_in + accu_uit
* de resultaten zet je samen met het begintijdstip van ieder uur in een spreadsheet<br>
  dat ziet er dan als volgt uit: <br>
  ![img_1.png](./images/img_1.png)
* daarnaast begin je een nieuwe tabel met in de eerste kolom de getallen 0, 1 tot en met 23
* in de tweede kolom bereken je met "averageif" (of in libreoffice "gemiddelde.als") het gemiddelde van de baseloadkolom voor het uur 0, 1 enz. 
  Dat ziet er dan als volgt uit: <br>
  ![img_2.png](./images/img_2.png)
* de 24 getallen uit de tweede kolom vul je in in de lijst.

### **dao.graphics.backend**
Het programma draait op een groot aantal operating systemen en architecturen, Voor het presenteren en opslaan van grafieken
maakt het programma gebruik van de bibliotheek **matplotlib**. Die probeert de correcte backend (canvas) te detecteren,
maar dat wil niet altijd lukken. Je kunt met deze instelling de voor jou goed werkende backend selecteren en instellen.
Je hebt de keuze uit de volgende backends: MacOSX, QtAgg, GTK4Agg, Gtk3Agg, TkAgg, WxAgg, Agg.<br>
**Gtk3Agg** werkt goed op Ubuntu met desktop.<br>
**Agg** werkt goed op een headless linux (zoals Rasberry PI of Ubuntu in een VM).<br>
Laat de keuze blanco (**""**, de standaard) om **Agg** te gebruiken. In de huidige configuratie staat deze instelling onder `dao.graphics.backend`.

### dao.graphics
* style: hier kun je de stijl van je grafiek definieren.<br/>
Je hebt de keuze uit de volgende opties:
  * default (witte achtergrond)
  * dark_background (donkere achtergrond)
  * bmh (=Bayesian Methods for Hackers)
  * fivethirtyeight
  * ggplot
  * grayscale (werkt niet helemaal)
  * Solarize_Light2 (als door de zon beschenen)<br/>
  
   Meer informatie:``https://matplotlib.org/stable/gallery/style_sheets/index.html```

* `battery_balance`: "True" of "False", default "True" <br>
Deze optie bepaalt of je een grafiek van de energiebalans van je batterij(en) te zien krijgt.<br>

Voor de lijngrafieken van de prijzen kun je met **True** of **False** kiezen welke je wil zien:
* `prices_consumption`: prijzen voor levering, default = True
* `prices_production`: prijzen voor teruglevering (ex belasting), default = False
* `prices_spot`: de kale day ahead prijzen, default = True
* average consumption": gemiddelde prijs voor levering, default = True

### **optimize.strategy**
Het programma kent twee strategieën die je kunt inzetten om het voor jou optimale energieverbruik
en teruglevering te realiseren.<br>
Je kiest er één uit de betreffende naam in te vullen:
Bijvoorbeeld `strategy: minimize cost` onder `optimize`.<br>
De twee strategieën zijn:
  * minimize cost<br> (default)
    Als je deze kiest worden je batterij en je verbruiken zo ingezet dat deze leiden tot de laagste 
    kosten (= hoogste opbrengst)
Als voorbeeld levert deze het volgende resultaat:
  ![img_3.png](./images/img_3.png)
  * minimize consumption<br>
    Deze strategie minimaliseert je levering (kWh) en streeft daarmee naar "nul op de meter" bij zo laag mogelijke kosten.
    Eerst haalt DAO zo weinig mogelijk van het net. Kunnen batterij en zonnepanelen niet alles dekken, dan haalt DAO de rest in de goedkoopste uren.
    Is er te veel energie, dan verkoopt DAO het overschot in de duurste uren.
    Hoe streng dit gebeurt stel je in met **consumption weight** (zie daar).
Onder dezelfde condities levert deze strategie een ander verbruikspatroon op:
  ![img_4.png](./images/img_4.png)

### **optimize.max_gap**
De optimaliseringsberekening stopt als het verschil tussen twee interaties kleiner is dan de ingestelde "max gap".
Standaard (default) staat max_gap op 0.005 (een halve euro cent).
Als een berekening te lang duurt kun je deze waarde ophogen tot maximaal 1.0.
**max gap** is een **flex setting** die je zowel direct in je instellingen kunt instellen, maar hij kan ook ingesteld worden met een entity in HA.  
In dat geval geef je bij je setting geen getal op maar de naam van entity in HA.
Bijvoorbeeld: `max_gap: input_number.dao_max_gap` onder `optimize`.

### **optimize.consumption_weight**
Alleen van belang bij de strategie "minimize consumption". Default 10 (euro/kWh).<br>
Het bedrag in euro dat je per kWh wilt opgeven om geen stroom van het net te halen.
DAO haalt alleen extra stroom van het net als dat meer dan dit bedrag per kWh oplevert.
Het is een weging voor de berekening, geen echte kosten: je ziet het niet terug in de kosten, de winst of het overzicht.

| waarde | wat DAO doet |
|---|---|
| 10 (default) | Eerst zo min mogelijk van het net, ook als de batterij daarvoor onder het "optimal lower level" moet. Daarna zo goedkoop mogelijk. |
| 1 | Haalt iets meer van het net als dat de straf voor een lege batterij of EV vermijdt. |
| 0,05 – 0,5 | Gedeeltelijk. DAO handelt minder, maar haalt nog stroom van het net als dat goed betaalt. |
| 0 | Gelijk aan "minimize cost". |

Zonder salderen (tax refund uit) is teruglevering minder waard dan zelf verbruiken.
Bij alleen zonnepanelen en batterij dekt DAO dan met een waarde van 0,2 tot 0,5 al bijna al het verbruik zelf; met een boiler, warmtepomp of EV is 1 nodig.<br>
Een waarde buiten 0 - 100 wordt afgekapt; is de waarde geen getal (bijvoorbeeld een entity die "unavailable" is), dan rekent DAO met 10.<br>
**consumption weight** is een **flex setting**: je kunt ook de naam van een entity in HA opgeven.
Bijvoorbeeld: `consumption_weight: input_number.dao_consumption_weight` onder `optimize`.

### **notifications**

 * `notification_entity` (default "")<br>
Maak in Home Assistant een helper aan in de vorm van een input_text.
Wanneer er problemen ontstaan tijdens de berekening of tijdens het ophalen van gegevens dan wordt
hier een in betreffende helper een tekst gezet.
Desgewenst kun je met behulp van een automatisering een notificatie starten naar analogie van onderstaand voorbeeld: <br>
````
alias: Notification DAO
description: Send notification from DAO
trigger:
  - platform: state
    entity_id: input_text.notification_dao
condition: []
action:
  - service: notify.mobile_app_nokia_7_plus
    data:
      message: "{{ trigger.to_state.state }}"
      title: DAO let op
      data:
        color: blue
        sticky: true
        ttl: 0
        priority: high
mode: single
````
* opstarten (default "False")
* berekening (default "False")<br> 
Met "True" of "False" geeft je aan of je een notificatie wilt bij het opstarten van het programma
en bij het uitvoeren van een optimaliseringsberekening
*  last activity entity (default "")<br>
In deze entity (helper van het type input_datetime) wordt de datum-tijd weggeschreven als er door het programma 
een activiteit is uitgevoerd (berekening, ophalen prijzen enz). Als deze helper niet uurlijks wordt geupdate kun je daar in
Home Assistant met een automatisering een alarm notificatie op zetten. <br>
Voorbeeld van een watchdog timer in HA:
````
alias: DAO herstart watchdog timer
description: ""
trigger:
  - platform: state
    entity_id:
      - input_datetime.dao_laatste_activiteit
condition: []
action:
  - service: timer.start
    data:
      duration: "01:01:00"
    target:
      entity_id: timer.dao_watchdog_timer
mode: single
````
Zodra de timer voltooid is er wat loos. Als je aan deze functionaliteit geen behoefte hebt kun je de entity instelling weglaten uit de options.

### **grid**<br>
* max_power: (default 17) Hier geef in je kW het maximale vermogen op van je netwerkaansluiting. 
    Een netwerkaansluiting van 3 x 25 A = 3 x 25 x 230 = 17 kW. Het programma zal er voor zorgen dat dit maximum niet zal worden overschreden.<br>

### **boiler**<br>
Instellingen voor optimalisering van het elektraverbruik van je warmwater boiler
   * `boiler_present`: True of False (default False). Als je False invult worden onderstaande boiler-instellingen genegeerd.
   * `entity_enabled`: entiteit in ha die aangeeft of je boiler is ingeschakeld. Tijdens vakantie kun je hiermee richting
DAO aangeven dat de boiler niet hoeft te worden ingepland.
   * `entity_actual_temp` : entiteit in ha die de actuele boilertemp. presenteert (in °C)
   * `entity_setpoint`: entiteit die de ingestelde boilertemp. presenteert (in °C)
   * `entity_hysterese`: entiteit die de gehanteerde hysterese voor de boiler presenteert (in K)
   * `cop`: de cop van de boiler bijv. 3: met 1 kWh elektriciteit wordt 3 kWh warm water gemaakt (een elektrische boiler heeft een cop = 1)
   * `cooling_rate`: gemiddelde afkoelsnelheid van de boiler in K/uur
   * `volume`: inhoud van de boiler in liter  
   * `heating_allowed_below`: temperatuurgrens in °C waaronder de boiler mag worden opgewarmd
   * `elec_power`: elektrisch vermogen van de boiler in W
   * `activate_entity`: entiteit (meestal van een inputhelper) waarmee de boiler opwarmen wordt gestart
   * `activate_service`: naam van de service van deze entiteit. Voor een input_button is dat "press", voor een input_boolean is "turn_on".
   * `switch_entity`: entiteit van een input_boolean, waarmee je het opwarmen van de boiler kunt starten.<br>
Let op: DAO zet alleen de input-Booelan naar "on". Je moet met een automationgetriggerd door deze boolean alsnog zelf de boiler-schakelaar omzetten en met diezelfde automation de input_boolean weer op "off" zetten.
   * `boiler_heated_by_heatpump`: True of False (default True). Als de boiler wordt opgeward door de warmtepomp zal het gebruik van de warmtepomp voor verwarming
rekening houden met het gebruik van de wp door de boiler en vive versa. De wp zal dan nooit tegelijk in bedrijf zijn voor de boiler en voor de verwarming. 

#### Direct starten
Je kunt met DAO "direct starten" van de boiler configureren. <br>
Daarvoor is een extra **optionele** entity beschikbaar `entity_instant_start`, een input_boolean. <br>
Door deze op "on" te zetten vertel je DAO dat je de boiler direct wil gaan verwarmen.
Je zult zelf in HA nog de volgende zaken moeten configureren (zie voor meer uitleg **direct laden** bij electric vehicle):
* een rest-commando (in configuration.yaml) om DAO direct te laten rekenen
* een automation die getriggerd wordt door de state-wijziging van de entity die je hebt ingevuld bij `entity_instant_start`.

### **heating**<br>
Dit onderdeel is nog in ontwikkeling. 
  * `heater_present`  als **true** zal de warmtepomp worden ingepland als **false** wordt er geen warmtepomp ingepland.
  * `entity_hp_enabled`:  een 'binary_sensor' of input_boolean die aangeeft of de aanwezige warmtepomp in bedrijf is (waarde is **on** en moet worden ingepland of dat hij uit staat (waarde is **off**) door bijvoorbeeld de zomer of een vakantie en niet mag worden ingepland.
  * `entity_hp_heat_demand` : een 'binary_sensor' of input_boolean die aangeeft of er directe warmtevraag is in de woning (bijvoorbeeld via een thermostaat). aan de warmtepomp. Als "on" zal de inzet van de warmtepomp vanaf het eerste uur worden geoptimliseerd. Als "off" zal het eerste uur de warmtepomp altijd uit zijn en de inplanning worden berekend vanaf het volgende uur.
  * `degree_days_factor`: kWh/K.dag hoeveel thermische kWh is er nodig per graaddag (met de `degree_days_base_temperature` als referentietemperatuur).<br>
     Zet deze op 0 als je geen warmtepomp hebt zodat er ook geen warmtevraag is. <br>
Behalve een getal kun je hier ook een HA entiteit (bijv een input_number) 
opgegeven, zodat je in HA deze factor kunt berekenen op basis van wind- en/of zonprognoses. 
  * **degree_days_base_temperature**: de stookgrens in °C (getal tussen 0 en 30, default 16).
     Is de verwachte gemiddelde etmaaltemperatuur gelijk aan of hoger dan deze waarde, dan zijn er geen graaddagen
     en wordt de warmtepomp niet ingepland. Onder deze grens is het aantal graaddagen per dag
     `(stookgrens - gemiddelde buitentemperatuur)`, gewogen met een seizoensfactor.
     Verhoog de waarde als jouw woning al bij een hogere buitentemperatuur gaat stoken,
     verlaag hem voor een goed geïsoleerde woning. Bij het weglaten van deze instelling blijft 16°C gelden.
   * `entity_heat_produced` : HA 'sensor' entiteit die aangeeft hoeveel kWh thermische energie vandaag al is geleverd door de warmtepomp.
   * **adjustment**. Je hebt de keuze uit drie soorten regelingen:
     * "on/off" :  voor een aan/uit warmtepomp waarvan de aan/uit thermostaat stand door HA entiteit `entity_hp_heat_demand` wordt gegeven. HA entiteit `entity_hp_switch` moet dan worden gebruikt
	 om de warmtepomp aan/uit te schakelen middels een automation in HA. DAO rekent de optimale inzet van de warmtepomp uit. De COP en vermogen waarop de warmtepomp draait hangen af van de voorspelde buitentemperatuur en dienen door 
     HA te worden berekend en aan DAO te worden doorgegeven middels de `entity_hp_cop` en `entity_hp_power` entiteiten (zie hieronder).
     * "power" :
     * "heating curve" :
  * **stages** : een lijst met vermogens schijven van de wp: hoe hoger het vermogen hoe lager de cop (niet voor on/off warmtepomp)

     * `max_power`: het maximum elektrische vermogen van de betreffende schijf in W
     * `cop`: de cop van de wp behorende bij deze schijf. Dus een cop van 7 met een vermogen van 225 W 
        betekent een thermisch vermogen van 7 x 225 = 1575 W
   * `entity_adjust_heating_curve`: entiteit waarmee de stooklijn kan worden verschoven (niet voor on/off warmtepomp).
   * `adjustment_factor`: float K/10% Het aantal graden voor de verschuiving van de stooklijn als de actuele
      da prijs 10% afwijkt van het daggemiddelde (niet voor on/off warmtepomp).
   * `min_run_length` : minimaal aantal uren [1-5] dat de warmtepomp achter elkaar moet draaien (alleen voor on/off warmtepomp en om te voorkomen dat de warmtepomp teveel schakelt).
   * `entity_avg_outside_temp` : HA 'input_number' entiteit die de door DAO voorspelde buitentemperatuur in °C bevat (hiermee kun je mbv een automation in HA de COP en het vermogen van een on/off warmtepomp in berekenen).
   * `entity_hp_cop` : HA 'sensor' entiteit die aangeeft wat de COP van de warmtepomp is bij een gegeven buitentemperatuur (alleen voor on/off warmtepomp). Bijvoorbeeld voor een Daikin Altherma 8kW: <br>
    ![cop.png](./images/COP.png)
   * `entity_hp_switch` : HA 'input_boolean' entiteit die de warmtepomp middels een automation in HA in- of uitschakelt.
   * `entity_hp_power` : Bij "on/off" warmtepomp: HA 'sensor' entiteit die aangeeft op welk vermogen in kW de warmtepomp zal draaien bij een gegeven buitentemperatuur. Bij "power" warmtepomp: HA 'input_number' entiteit waarin DAO
   het optimaal berekende vermogen in kW zet. Bijvoorbeeld voor een Daikin Altherma 8kW: <br>
    ![power.png](./images/power.png)

### **battery**<br> 
  De gegevens en de instellingen van geen, een of meer batterijen
  Je kunt de batterij instellingen herhalen als je meer dan een batterij hebt, of je laat de lijst leeg (geen batterij)
   * name: de naam van de batterij (komt terug in rapportages)
   * `entity_actual_level`: entiteit die in procenten de actuele SoC van de batterij presenteert
   * capacity: capaciteit van de batterij in kWh  
   * `lower_limit`: onderste SoC limiet (tijdelijk)
   * `upper_limit`: bovenste SoC limiet in %
   * `optimal_lower_level`: onderste SoC limiet voor langere tijd in %, default lowerlimit, dus dan geen optimal lower level
   * `penalty_low_soc`: de kosten per uur en per procent dat de SoC onder de optimal low soc verblijft in euro/%.uur (default 0.0025 euro/%.uur)
   * `entity_min_soc_end_opt`: (default 0) entity in home assistant (input_number), waarmee je de
     minimale SoC in procenten kunt opgeven die de batterij aan het einde van de berekening moet hebben. Hiermee kun je dus de hele grafiek een beetje "optillen" terwijl de SoC tussendoor wel lager kan worden. 
   * `entity_max_soc_end_opt`: (default 100) entity in home assistant (input_number), waarmee je de
     maximale SoC in procenten kunt opgeven die de batterij aan het einde van de berekening moet hebben <br>
     **opmerking:** met deze twee instellingen kunt je bereiken dat de batterij aan het eind "leeg" of "vol" is. Een lage batterij 
     kan zinvol zijn als je de dag(en) na de berekening veel goedkope stroom en/of veel pv productie verwacht. Een volle batterij 
     kan zinvol zijn als je juist dure stroom en/of weinig eigen pv-productie verwacht. 
   * `charge_stages`: hier vul je een zelf te kiezen aantal stappen of schijven in voor het laden via de omvormer. In een drie fase systeem tel je het vermogen van alle omvormers bij elkaar op.
    Per schijf vul je in: 
     * power: het maximale vermogen van de schijf in W. Het minimale vermogen van de schijf 
       is het maximale vermogen van de vorige schijf.
     * efficiency: de efficiency (het rendement) voor deze schijf als een factor van 1. 
       Voor de duidelijkheid: je vult hier de efficiency van omvormer van ac naar dc in. 
       Het rendement van de batterij (dc to bat) vul je hieronder in.<br>
   Bijvoorbeeld: {"power": 300.0, "efficiency": 0.949} <br>
   De eerste schijf is altijd: {"power": 0.0, "efficiency": 1},
   De "power" van de laatste schijf geeft ook het maximale vermogen van de omvormer
   * `discharge_stages`: op dezelfde wijze als de "charge stages" vul je hier voor het ontladen een aantal stappen of schijven in voor het ontladen via je omvormer/inverter.
   * `reduced_hours` beperkt dagelijks het maximale laad- en ontlaadvermogen van de omvormer. Geef per tijdvenster
     `from` (inclusief) en `till` (exclusief) op als lokale tijden in 24-uursnotatie HHMM en `power` in watt. Gebruik
     `130` voor 01:30 en `2400` voor het einde van de dag. Een venster met een eindtijd vóór de begintijd loopt over
     middernacht. Als een venster een deel van een rekeninterval raakt, geldt de limiet voor het hele interval. Bij overlap geldt de laagste
     vermogenslimiet. Gebruik `[]` als je geen tijdvensters wilt instellen. Bij de upgrade naar configuratieversie 3
     worden bestaande uur-vermogenparen automatisch omgezet naar tijdvensters.

     ```yaml
     reduced_hours:
       - from: 1200
         till: 1300
         power: 1000
     ```
   * `minimum_power` (in W): minimaal laad-/ontlaadvermogen
   * `dc_to_bat_efficiency`: efficiency van het laden van de batterij vanuit dc (factor van 1)
   * `dc_to_bat_max_power` (optioneel): het maximum vermogen in W dat nooit zal worden overschreven van de energie van de dc-busbar naar de batterij.
Dit is met name van belang bij hybride omvormers waar naast de invoeding vanuit ac er ook invoeding kan zijn vanuit pv. 
Wanneer deze instelling wordt weggelaten zal deze instelling 2 x het laadvermogen aan ac-zijde bedragen.
   * `bat_to_dc_efficiency`: efficiency van het ontladen van de batterij naar dc (factor van 1)
   * `bat_to_dc_max_power` (optioneel): het maximum vermogen in W dat nooit zal worden overschreven van de energie van de batterij naar de dc-busbar.
Dit is met name van belang bij hybride omvormers waar naast de invoeding vanuit ac er ook invoeding kan zijn vanuit pv. 
Wanneer deze instelling wordt weggelaten zal deze instelling 2 x het ontlaadvermogen aan ac-zijde bedragen.
   * `cycle_cost`: afschrijfkosten (in euro) van het laden of ontladen van 1 kWh. Let op, dit wordt meegerekend zowel bij laden als ontladen, halve cycles dus. Als je bijvoorbeeld 12 cent per kWh per hele cycle hanteert vul je hier 0.06 EUR/kWh in.
   * `entity_set_power_feedin`: entiteit waar je het te laden / ontladen vermogen inzet
   * `entity_set_operating_mode`: entiteit waarmee je het ess aan/uit zet, maak hiervoor een input_select aan met minimaal de opties "Aan" en "Uit". Met de opties hieronder kunnen alternatieve waardes worden gezet mocht je entity iets anders dan "Aan" en "Uit" gebruiken
   * `entity_set_operating_mode_on`: de waarde die wordt verstuurd om de batterij aan te zetten. Standaard "Aan"
   * `entity_set_operating_mode_off`: de waarde die wordt verstuurd om de batterij uit te zetten. Standaard "Uit"
     
 Het is aan jou of jij hiermee een automatisering wilt triggeren die de omvormer aan / uit zet.
   * `entity_stop_inverter` (was entity stop victron): entiteit waarmee je datum/tijd opgeeft wanneer het ess moet stoppen
   * `grid.entity_balance_switch` is de entiteit waarmee je Home Assistant in samenwerking met de omvormer op "balanceren" zet (overrult set power feedin)<br>
Hiermee zorg je ervoor dat er geen levering c.q. teruglevering aan het net plaatsvindt. 
Deze optie wordt met name interessant en bruikbaar als er een verschil is in tarief tussen 
leveren en terugleveren. Bijvoorbeeld als je niet meer kunt salderen. Maar ook bij de 
strategie "nul op de meter", zal het programma vaker van deze mogelijkheid gebruik willen maken. 
* `entity_from_battery` (input_number, optioneel): het programma berekent voor het eerstkomende uur het dc-vermogen waarmee de batterij wordt
ontladen (+) of geladen (-). Deze waarde (in W) wordt na de berekening opgeslagen in deze entiteit
* `entity_from_pv` (input_number, optioneel): idem het dc-vermogen dat via mppt of anderszins door
pv wordt geleverd (alleen +)
* `entity_from_ac` (input_number, optioneel): idem het dc-vermogen dat de inverter ontvangt (+) of
teruglevert (-) aan het net.
* `entity_calculated_soc` (input_number, optioneel): de berekende waarde van de SoC (in %)
aan het einde van het lopende uur 
 
   * solar lijst van pv installaties die direct invoeden op je batterij (mppt)<br>
     Per pv-dc installatie geef je de volgende gegevens op:
       * name: de naam van je pv installatie
       * `max_power`: het maximale vermogen in kW dat je installatie kan leveren. Je gebruikt dit als het maximale vermogen van je mppt minder is dan het maximale vermogen van je panelen.
     Je geeft hier dan het maximale vermogen op van je mppt. 
     * `entity_pv_switch`:
       * een entity (meestal een helper in de vorm van een input_boolean), waarmee je
       de betreffende pv installatie aan/uit kunt zetten en die het programma gebruikt om bij hele lage inkoopprijzen 
       (of beter lage of negatieve terugleververgoedingen) de pv uit te zetten.<br>
       * Als je deze regel weglaat of je vult ""(default waarde) in. Dan zal het programma je pv installatienooit uitzetten (ook niet bij negatoeve prijzen). 
       Je kunt dit toepassen als je omvormer het uitzetten niet ondersteunt zodat het programma anderszins probeert een (iets minder) 
       optimale oplossing te berekenen. 
     * strings:  
       een lijst van een of meer strings. Per string geef je op
       * tilt: de helling van de panelen in graden; 0 is vlak, 90 is verticaal  
       * azimuth: richting in graden met de klok mee vanaf het noorden. 0° en 360° zijn noord, 90° is oost, 180° is zuid en 270° is west.
       * capacity: capaciteit in kWp  
       * `yield_factor` is de opbrengstfactor van je panelen in kWh/(J/cm²).<br>
       Deze bereken je als volgt: <a name="pv_yield"></a> `yield = kWh/400000` waarbij `kWh` de werkelijke opbrengst is in een jaar.  
         * Een eerste schatting van de jaarlijkse opbrengst is 850 kWh per kWp geïnstalleerd vermogen.
           Bij 6 kWp is dat 5100 kWh per jaar. De `yield_factor` wordt dan 0,01275 kWh/(J/cm²).<br>
         * De gemiddelde direct opvallende straling gesommeerd over een jaar is "ongeveer" 400.000 J/cm².<br>
         * Als jouw "geschatte" jaaropbrengst van je panelen stelt op 5100 kWh dan wordt de yield:
5100 / 400.000 = 0,01275 kWh/(J/cm²). Let op, de yield is afhankelijk van de capaciteit van jouw installatie<br>
         * Zo kun je voor iedere pv installatie een eerste schatting maken.<br>
          * Na een week kun je de berekende geprognotiseerde productie vergelijken met de werkelijke productie en dienovereenkomstig de yield aanpassen:
stel geprognoticeerd/berekend = 50 kWh gemeten is: 40 kWh dan wordt de nieuwe yield = oude_yield * 40 / 50. <br>

     * **Opmerking**: als je 1 string hebt kun je "strings" weglaten en de gegevens van de string direct invullen bij de installatie.

### **solar**
  Lijst van pv installaties die dmv een omvormer (of mini omvormers) direct invoeden op je ac installatie<br>
  Per pv installatie geef je de volgende gegevens op:<br>
  * name: de naam van je pv installatie
  * `max_power`: het maximale vermogen in kW dat je installatie kan leveren. Je gebruikt dit als het maximale vermogen van je mppt minder is dan het maximale vermogen van je panelen.
* `entity_pv_switch`:
  * een entity (meestal een helper in de vorm van een input_boolean), waarmee je
  de betreffende pv installatie aan/uit kunt zetten en die het programma gebruikt om bij hele lage inkoopprijzen 
  (of beter lage of negatieve terugleververgoedingen) de pv uit te zetten.<br>
  * Als je deze regel weglaat of je vult ""(default waarde) in. Dan zal het programma je pv installatienooit uitzetten (ook niet bij negatoeve prijzen). 
  Je kunt dit toepassen als je omvormer het uitzetten niet ondersteunt zodat het programma anderszins probeert een (iets minder) 
  optimale oplossing te berekenen. 
* strings:<br> 
  een lijst van een of meer strings. Per string geef je op
  * tilt : de helling van de panelen in graden; 0 is vlak, 90 is verticaal  
  * azimuth: richting in graden met de klok mee vanaf het noorden. 0° en 360° zijn noord, 90° is oost, 180° is zuid en 270° is west.
  * capacity: capaciteit in kWp 
  * `yield_factor`: opbrengstfactor van je panelen in kWh/(J/cm²)
(voor het bepalen van deze factor zie [hierboven](#pv_yield))  
    
* **Opmerking**: als je 1 string hebt kun je "strings" weglaten en de gegevens van de string direct invullen bij de installatie.

Bij migratie naar configuratieversie 3 wordt `orientation` automatisch omgezet naar `azimuth` met `(orientation + 180) % 360`. Zo wordt `orientation: 0` (zuid) bijvoorbeeld `azimuth: 180`. Dit geldt zowel voor AC-panelen als voor panelen die direct op een batterij zijn aangesloten.
 
### **electric_vehicle**
   Ook hier kun je kiezen uit een lege lijst (= geen auto) of een of meer auto's.
   * name: de naam van de auto (komt straks terug in rapportages)
   * capacity: capaciteit batterij in kWh   
   * `entity_position`: entiteit die aangeeft of de auto "thuis" (home) is
   * `charge_three_phase` , true of false (default true): of de EV met drie fasen wordt geleden
   * `entity_actual_level`: entiteit die aangeeft hoe ver de auto is geladen (in %)
   * `entity_plugged_in`: entiteit die aangeeft of de auto is ingeplugged
   * `charge_stages`: list of ampere/efficiency waarmee geladen kan worden. Er moeten minimaal twee rijen worden ingevuld (0 A en x A) en per rij:
     * ampere (over een fase)
     * de efficiency van de lader bij deze laadstroom (default 1)
   * `charge_scheduler`: oplaad scheduler
     * `entity_set_level`: entiteit van een input helper die aangeeft tot welk niveau moet worden
     geladen in %; als het niveau van de accu hierboven zit zal er het opladen ook niet worden ingepland (zie ook "level margin") 
     * `level_margin` (default 0) in %: als een berekening. Deze marge wordt in acht genomen voor het inplannen van het opladen van de accu.
     Dus als je 90% hebt ingesteld als gewenst niveau, maar het niveau is gezakt naar 89% en je hebt als level marge 2%  
     ingesteld dan zal het opladen niet worden ingepland. In deze situatie zal pas onder de 88% het opladen worden ingepland,
     waarbij dan wel zal worden geladen tot 90%
     * `entity_ready_datetime`: entiteit van een input_datetime die het tijdstip en eventueel de datum weergeeft hoe laat de auto op het gewenste niveau moet zijn.
     Je kunt zelf kiezen of je een helper met of zonder datum gebruikt. Een helper zonder datum zal er altijd voor zorgen dat de auto iedere dag op hetzelfde
     gewenste tijdstip is geladen. Een helper met datum zul je steeds moeten updaten maar heeft wel als voordeel dat je verder in de toekomst kunt plannen. <br>
     * Er zal alleen geladen worden als het eindtijdstip binnen het tijdvenster van het optimaliseringsprogramma valt. 
     Het begintijdstip van venster is het huidige uur en het eindtijdstip is het laatste uur waarvoor nog dynamische prijzen bekend zijn in het programma.
   * `charge_switch`: entiteit waarmee het laden aan/uit kan worden gezet. Dit kan een helper zijn die bij wijziging naar "aan"/"true" een automatisering triggert.
   * `entity_set_charging_ampere`: een entiteit (input_number) waarin het programma de berekende hoeveelheid
 ampere kan doorgeven aan HA. Deze kan door een automatisering worden gebruikt om de auto eventueel eerst uit de slaap-modus te halen(Tesla) en
 en daarna de ingeschreven waarde naar de lader te sturen.
   * `entity_stop_charging`: Dit is een optionele aanvulling te gebruiken bij het inplannen van het laden van een elektrische auto.
Soms komt het voor het beter is om in een uur maar een deel van dat uur met een beter rendement (en een hoger vermogen)
de auto te laden. Je kunt nu bij je instellingen een entiteit opgeven (entity stop charging) waarin het programma het eindstip van het 
berekende eindstip opslaat van de oplaadactie in het betreffende (alleen  als er niet een heel uur hoeft te worden geladen).
Je zult daar dan zelf in HA een automatisering voor moeten maken die wordt getriggerd op het betreffende tijdstip.<br/>
Voorbeeld:<br> 
```
alias: Stop laden auto op tijd
description: Stopt laden als tijdstip daar is
trigger:
  - platform: time
    at: input_datetime.stop_laden_ev
condition: []
action:
  - service: input_datetime.set_datetime
    data:
      datetime: "2000-01-01 00:00:00"
    target:
      entity_id: input_datetime.stop_laden_ev
  - service: input_boolean.turn_off
    target:
      entity_id: input_boolean.auto_laden
    data: {}
mode: single

```
#### Direct laden
Je kunt met DAO "direct laden" configureren. <br>
Daarvoor zijn twee extra **optionele** entities beschikbaar:
* `entity_instant_start`: een input_boolean, door deze op "on" te zetten vertel je DAO dat je direct wilt gaan laden.
* `entity_instant_level`: een input_number, waarmee je het uiteidelijke soc-level van direct laden kunt instellen (in %)).
Laat je deze weg dan laadt DAO door tot 100% SoC is bereikt.<br>

Je zult zelf in HA nog de volgende zaken moeten configureren:
* een rest-commando (in configuration.yaml) om DAO direct te laten rekenen:<br>
```
  rest_command:
    start_dao_calc:
      url: http://<ip-address>:<port>/api/run/calc_zonder_debug
      verify_ssl: false
```
* Hierbij zijn ip-address het ip-adres van de machine waarop DAO draait
Het poortnummer waarop DAO luistert naar web- en api-verzoeken (meestal 5000)
* een automation die getriggerd wordt door de state-wijziging van de entity die je hebt ingevuld bij `entity_instant_start`.<br>
Bijvoorbeeld (in dit voorbeeld zijn ook de entities voor direct starten van een boiler en een wasmachine opgenomen):
````
alias: Start berekening DAO via rest
description: Start berekening DAO
mode: single
triggers:
  - entity_id:
      - input_button.start_day_ahead_berekening
      - input_boolean.instant_start_ev_charging
      - input_boolean.instant_start_boiler
      - input_boolean.instant_start_wasmachine
    trigger: state
conditions: []
actions:
  - data: {}
    action: rest_command.start_dao_calc
````
Als het einddoel (de waarde van de entity die je hebt ingevuld bij "entity instant level", of 100%) 
is bereikt zul je de input-boolean die de start-actie heeft getriggerd ook uit moeten zetten dat kan met een 
automation die getriggerd wordt door het actuele soc-level van de accu van je auto:
Voorbeeeld:
````commandline
alias: Stop direct laden auto
description: ""
triggers:
  - entity_id:
      - sensor.auto_actual_soc
    above: input_number.direct_laden_gewenst_niveau
    trigger: numeric_state
actions:
  - data: {}
    entity_id: input_boolean.instant_start_ev_charging
    action: switch.turn_off
mode: single
````

### **machines**

Je kunt hier 0, 1 of meer huishoudelijke apparaten definieren, waarvan de inzet zal worden berekend door het programma.
Je vult de apparaten in de vorm van een lijst: [].
Per apparaat geef je de volgende instellingen mee:
 * name: de naam van het apparaat
 * programs: een lijst met programma's (gebruiksmogelijkheden) van het apparaat. 
   Per programma heb je twee instellingen:
   * name: de naam van het programma
   * power: een lijst van vermogens in watt; dat is een lijst met per kwartier het gemiddelde vermogen van het apparaat met het betreffende programma.
   Als je dit niet weet kun je het inschatten, maar je kunt het ook met een energiemeter vaststellen.<br>
   
   Opmerkingen:
   * Het aantal getallen dat je opgeeft bij power bepaalt tevens hoe lang het programma duurt. Ieder getal staat voor een kwartier. Dus 6 getallen betekent dat het programma 1,5 uur duurt.
   * Het is gewenst dat je 1 programma definieert met de naam "uit" of "off" met een lege lijst bij "power".
 * `entity_start_window` (verplicht): geef hier de naam op van een helper (input_datetime, gedefinieerd als "tijd"), waarin je het
 begintijdstip van de periode definieert waarin het apparaat zijn programma moet gaan afdraaien. Dus het tijdstip waarop hij op zijn vroegst mag beginnen.
 * `entity_end_window` (verplicht): idem maar dan het eindstip van de betreffende periode. Het tijdstip waarop hij uiterlijk klaar moet zijn
 * `entity_selected_program` (verplicht): Dit is de naam van een helper (input_select), waarmee je in HA het programma selecteert dat moet gaan draaien.
 Het is je eigen verantwoordelijkheid om de namen van de diverse programma's zoals je die bij de instellingen definieert ook weer als optie te definieren bij de helper.
 * `entity_calculated_start` (optioneel): de naam van een helper (input_datetime, gedefinieerd als datum en tijd). Het programma
 zal het berekende begintijdstip van de run van de machinein deze entiteit weergeven. Je kunt dit tijdstip gebruiken als een trigger van een
 automation in HA om het apparaat aan te zetten
 * `entity_calculated_end` (optioneel): idem om het berekende eindstip van de run in HA weer te geven.
 * `entity_plan_locked` (optioneel) vergrendelt de planning als je bijvoorbeeld de uitgestelde start al op het apparaat hebt ingesteld.
 Zet deze helper (bijvoorbeeld `input_boolean.machine_plan_locked`) aan nadat DAO beide tijden heeft opgeslagen.
 Laat het gekozen programma ongewijzigd tot het klaar is. De vergrendeling heeft voorrang op direct starten.
 DAO controleert de helper opnieuw vlak voor het opslaan. Alleen `off` geeft de planning vrij.
 Je kunt de helper na afloop met een automatisering in Home Assistant uitzetten.
 
 Opmerkingen:
1. Het geheel kan er dan (per apparaat/machine) in HA als volgt uitzien:![img_13.png](./images/img_13.png)
2. Als een optimaliseringsberekening in een gedefinieerd "tijdwindow" valt dan zal er geen (her)berekening van de inplanning plaatsvinden.
3. Het is gewenst dat minimaal een van de twee "calculated" helpers wordt ingegeven, zodat het programma het resultaat
 kan communiceren naar HA
 
#### Direct starten
Je kunt met DAO "direct starten" configureren. <br>
Daarvoor is een extra **optionele** entity beschikbaar: `entity_instant_start`,
een input_boolean. <br>
Door deze op "on" te zetten vertel je DAO dat je direct de machine wilt starten met het ingestelde programma.
Je zult zelf in HA nog de volgende zaken moeten configureren (zie voor meer uitleg **direct laden** bij electric vehicle):
* een rest-commando (in configuration.yaml) om DAO direct te laten rekenen
* een automation die getriggerd wordt door de state-wijziging van de entity die je hebt ingevuld bij `entity_instant_start`.

**Opmerking**:
Je zult nooit precies aan het begin van een klok-kwartier een apparaat starten.
Echter zal DAO het in de berekening van de prognose van het verbruik en het toerekenen van de kwartiervermogen 
doen voorkomen alsof de start-actie aan het begin van het lopende kwartier is gestart.  


 ### **tibber**<br>
 * `api_url` is de URL van de Tibber-API, standaard "https://api.tibber.com/v1-beta/gql".
 * api_token: het token van de api van tibber  
  Deze vraag je als volgt op:  
   * log in met je account op https://developer.tibber.com/explorer  
   * de token staat boven onder de balk 
 
 ### report
Via het dashboard kun je met het programma diverse rapportages genereren.
Van de meeste sensoren houdt Home Assistant het verbruik bij in de historische database.
Dat geldt met name voor de sensoren die je hebt opgegeven (of kunt opgeven) bij de configuratie van het energiedashboard van HA.
Het programma gebruikt deze sensoren ook voor het berekenen van de baseload (basisverbruik) van je woning.
Default waarde is een lege lijst: []

Voorbeeld van rapportage-instellingen.

```yaml
report:
  entities_grid_consumption:
    - sensor.grid_consumption_low
    - sensor.grid_consumption_high
  entities_grid_production:
    - sensor.grid_production_low
    - sensor.grid_production_high
  entities_solar_production_ac:
    - sensor.solaredge_woning_ac_energy_kwh
    - sensor.solaredge_garage_ac_energy_kwh_2
  entities_solar_production_dc: []
  entities_ev_consumption: [sensor.fritz_dect_200_laadpunt_total_energy]
  entities_wp_consumption: [sensor.youless_meterstand]
  entities_boiler_consumption: []
  entities_machine_consumption: []
  entities_battery_consumption: [sensor.ess_grid_consumption]
  entities_battery_production: [sensor.ess_grid_production]
  co2_intensity_sensor: sensor.co2_intensity
```

#### CO2-emissie
Het programma beschikt over een mogelijkheid om je CO2-emissie te berekenen en te rapporteren.
Deze mogelijkheid moet je zelf activeren in enkele stappen:
1.  Activeer en configureer in Home Assistant de integratie: "Electricity Maps" (free tier, account).
2. Als het goed is gegaan komen er in HA twee sensoren bij, maar het gaat om de sensor **CO2-intensity** (g CO2 eq/kWh). <br>
Vul de naam van die sensor in bij report:<br> `co2_intensity_sensor: sensor.co2_intensity` (zie hierboven). De oudere vorm `"entity co2-intensity": ["sensor.co2_intensity"]` blijft ondersteund. Gebruik één sensor: meerdere intensiteitssensoren worden opgeteld en geven een onjuiste emissie.
3. Herstart DAO via Instellingen/Add-ons/DAO
4. Ga naar het dashboard van DAO en klik op Report.
5. Je krijgt nu (naast grid en balans) een extra rapportage item: **CO2**
![img_co2.png](./images/img_co2.png) <br />

**Opmerkingen**<br>
1. Helaas krijg je met een gratis account bij Electricity Maps geen historische data. HA slaat wel elk uur de gemiddelde waarde van de CO2intensiteit op in zijn database, dus je krijgt zo vanzelf historie in je HA-database.
2. Je krijgt met een gratis account ook geen prognoses van CO2-intensiteit in de komende uren dus een prognose
van de CO2-emissie (of nog mooier een optimalisering met als doelstelling "minimize CO2-emissie") zit er voorlopig niet in.

### Scheduler-instellingen
 Het programma maakt gebruik van een eenvoudige takenplanner. <br/>
 De volgende taken kunnen worden gepland:
   * **get_meteo_data**: ophalen van meteo gegevens bij meteoserver  
   * **get_tibber_data**: ophalen van verbruiks- en productiegegevens per uur bij tibber  
   * **get_day_ahead_prices**: ophalen van day ahead prijzen bij nordpool cq entsoe  
   * **calc_optimum**: bereken de inzet batterij, boiler en auto voor de komende uren, de inzet van het lopende uur 
wordt doorgezet naar de betreffende apparaten (tenzij het programma is gestart met de 
parameter debug)<br/>
   * **clean_data**: hiermee worden log en png bestanden in de mappen data\log\ respectievelijk data\images\ die ouder zijn dan `dao.keep_history_days` dagen verwijderd.
   * **calc_baseloads**: berekent voor 7 dagen per week en voor ieder uur van de dag het basisverbruik 

In `scheduler.schedule` heeft elke taak een `time` en een `action`. Schrijf `time` als een tekstwaarde in HHMM-notatie, bijvoorbeeld `'0955'`. Gebruik `xx` als uur om een taak ieder uur op dezelfde minuut te draaien, bijvoorbeeld `'xx00'` voor het hele uur.

---

## Api
De add-on beschikt over een api, waarmee allerlei relevante gegevens uit 
de database kunnen worden opgevraagd en bijvoorbeeld in HomeAssistant of een ander 
programma (bijv Excel) kunnen getoond. Ook kun je met de api bewerkingen en berekeningen opstarten.
Bijvoorbeeld (zie voor meer uitleg hierna):
* \<url>/api/run/\<commando>
* \<url>/api/report/\<variable>/\<period>?parameter=parameter_value <br/>

De ```<url>``` bestaat uit: ```http://<ip-adres>:<ip-poort>```.
Het ```<ip-adres>``` en de```<ip-poort>``` zijn hetzelfde als bij het dashboard.<br/> 

## \<url>/api/run/\<commando><br />
Met dit onderdeel van de api kun je via het dashboard alle berekeningen en bewerkingen
van het programma starten. Dit kan met **curl** maar ook kun je hiermee vanuit Home Assistant een bewerking of berekening uitvoeren. <br/>
Bij ```<commando>``` vul je een van de volgende commando's in:<br />
* ```calc_zonder_debug```: een optimaliseringsberekening wordt uitgevoerd. 
De resultaten worden doorgezet naar Home Assistant.<br />  
* ```calc_met_debug```: een optimaliseringsbereking wordt uitgevoerd. De resultaten worden **niet**
doorgezet naar Home Assistant.
* ```get_tibber```: haalt verbruiksgegevens (consumption, production, cost, profit) op bij Tibber en slaat deze op in de database<br/>
* ```get_meteo```: haalt prognose van meteogegevens op bij Meteoserver en slaat deze op in de database
* ```get_prices```: haalt de day-ahead prijzen voor de volgende dag op en slaat deze op in de database<br/>

Een uitgewerkt voorbeeld hoe je vanuit Home Assistant een berekening kunt starten:<br/>
- Maak een (of meer) rest-commands aan. <br/>
    Voeg de volgende code toe aan configuration.yaml van Home Assistant:<br/>
    ````
    rest_command:
      start_dao_calc:
        url: http://192.168.178.36:5000/api/run/calc_zonder_debug
        verify_ssl: false
    ````
-   Maak een helper aan Home Assistant bijvoorbeeld: ```input_button.start_day_ahead_berekening``` en
zet deze helper op een voor jou passende entity card.<br/>
- Maak een automatisering aan die wordt getriggerd als je op deze helper klikt.
Bijvoorbeeld:<br/>
    ````
    alias: Start berekening DAO via rest
    description: Start berekening DAO
    trigger:
      - platform: state
        entity_id:
          - input_button.start_day_ahead_berekening
    condition: []
    action:
      - service: rest_command.start_dao_calc
        data: {}
    mode: single
    ````

## \<url>/api/report/\<variable>/\<period>?\<param>=\<param_value>
**Opmerking**: Dit onderdeel werkt pas echt goed als de add-on prijs- en meteogegevens heeft opgehaald en opgeslagen in de database en 
met succes optimaliseringsberekeningen heeft uitgevoerd. <br>
Met deze api kun je diverse gegevens uit de database ophalen en deze kun je dan o.a. in Home Assistant
gebruiken om grafieken te maken met bijv. apex-charts (zie hieronder).<br/>
Voor **\<variabele>** kun je (voorlopig) een van de volgende mogelijkheden invullen (wordt uitgebreid):
- **da**<br/>
    Hiermee vraag je de day ahead prijzen op. Het programma retourneert de volgende gegevens (json):
```
  {"message": "Success",
  "data": [
    {
      "time_ts": 1743890400000,
      "time": "2025-04-06 00:00",
      "value": 0.653,
      "datatype": "recorded"
    },
    {
      "time_ts": 1743894000000,
      "time": "2025-04-06 01:00",
      "value": 0,
      "datatype": "recorded"
    },
    ...

```
per uur worden de drie prijzen geretourneerd:
  - ```da_ex```: kale day ahead prijs, excl. belasting, excl. btw en excl opslag leverancier
  - ```da_cons```: de day ahead prijs waarvoor jij elektriciteit koopt, dus inclusief energiebelasting, btw en opslag leverancier
  - ```da_prod```: de day ahead prijs waarvoor jij elektriciteit teruglevert. Dit is afhankelijk van: kun je nog salderen en in hoeverre
  (voorlopig is dit bij de meeste gelijk aan da_cons) 
- **consumption** <br/>
  Hiermee vraag je je verbruiksgegevens op. Bijvoorbeeld:<br/>

  ````
  {"message": "Success",
  "data": [
    {
      "time_ts": 1743890400000,
      "time": "2025-04-06 00:00",
      "value": 0.653,
      "datatype": "recorded"
    },
    {
      "time_ts": 1743894000000,
      "time": "2025-04-06 01:00",
      "value": 0,
      "datatype": "recorded"
    },
    ...
    ````

    De records van deze data bestaan uit de volgende attributen:

    - time_ts: datum tijd van het begintijdstip van het record als timestamp in milli seconden
    - time: datum tijd van het begintijdstip in leesbare vorm
    - value: de gevraagde waarde
    - datatype: kan zijn 
      - "recorded": daadwerkelijk gerealiseerd
      - "expected": de prognose dat het zo gerealiseerd gaat worden
- **production**<br/>
    Hiermee vraag je je teruglevering gegevens op. De indeling is hetzelfde als bij consumption.
- **cost**<br/>
    Hiermee vraag je je verbruikskosten op.
- **profit**<br/>
    Hiermee vraag je je teruglevering inkomsten op.
- **soc** of soc_0, soc_1 enz. <br>
    Hiermee vraag je de te verwachten SoC op van je batterij.
    Je krijgt alleen berekende prognoses terug.
    Als je meer dan 1 batterij hebt zijn er ook meer SoC's die je apart kunt opvragen:  
   - **soc** is de capaciteits-gewogen gemiddelde van de SoC's van alle batterijen
   - **soc_0** is de SoC van de eerste batterij
   - **soc_1** is de SoC van de tweede batterij
   - enz<br>
  
Verder kun je nog de volgende variabelen opvragen:
- **cons**, een korte alias voor consumption
- **prod**, een korte alias voorproduction
- **bat_in**, de energie die de batterij ingaat
- **bat_out**, de energie die uit de batterij komt
- **base**, de basislast
- **boil**, het energieverbruik van de boiler 
- **wp**, het energieverbruik van de warmtepomp
- **ev**, het energieverbruik van je ev's
- **pv_ac**, de energieproductie van je ac-gekoppelde zonnepanelen
- **pv_dc**, de energieproductie van je dc-gekoppelde zonnepanelen

Bij **\<period>** kun je de periode opgeven waarover je de gevraagde gegevens wilt ontvangen. 
Je kunt kiezen uit:
- **vandaag** met interval uur
- **vandaag_en_morgen** met interval uur
- **morgen** met interval uur
- **deze_week** met interval dag
- **vorige_week**  met interval dag
- **deze_maand**  met interval dag
- **vorige_maand**  met interval dag
- **dit jaar** met interval maand
- **vorig_jaar** met interval maand
- **dit_contractjaar**  met interval maand

Bij **pv_ac** en **pv_dc** wordt bij periode **vandaag_en_morgen** de voorspelling verlengd met een
of twee dagen of tot zover stralingsgegevens bekend zijn.

Het laatste stuk **?\<param>=\<param_value>** is facultatief.
Er zijn een parameter die je kunt invullen, De opgegeven parameter begint altijd met een 
vraagteken. 
- **cumulate=1**<br/>
    Als je cumulate opgeeft en je zet deze op "1" dan worden alle resultaten cumulatief berekend.
Bijvoorbeeld: ```<url>/api/report/profit/vorige_week?cumulate=1``` geeft als resultaat: <br/>
````
{
  "message": "Success",
  "data": [
    {
      "time_ts": 1742770800000,
      "time": "2025-03-24 00:00",
      "value": 11.6872498372,
      "datatype": "recorded"
    },
    {
      "time_ts": 1742857200000,
      "time": "2025-03-25 00:00",
      "value": 14.9270051299,
      "datatype": "recorded"
    },
    {
      "time_ts": 1742943600000,
      "time": "2025-03-26 00:00",
      "value": 17.7700805077,
      "datatype": "recorded"
    },
    {
      "time_ts": 1743030000000,
      "time": "2025-03-27 00:00",
      "value": 24.2873032184,
      "datatype": "recorded"
    },
    {
      "time_ts": 1743116400000,
      "time": "2025-03-28 00:00",
      "value": 31.4215470394,
      "datatype": "recorded"
    },
    {
      "time_ts": 1743202800000,
      "time": "2025-03-29 00:00",
      "value": 37.6845920782,
      "datatype": "recorded"
    },
    {
      "time_ts": 1743289200000,
      "time": "2025-03-30 00:00",
      "value": 37.8160016386,
      "datatype": "recorded"
    }
  ]
}
````

## Gebruik van deze api voor presentatie in Home Assistant


### Aanmaken van sensoren
Je maakt gebruik van de restful integratie van Home Assistant (https://www.home-assistant.io/integrations/rest/). 
Daarvoor maak je in ```configuration.yaml``` de gewenste sensoren aan.
Bijvoorbeeld:<br/>
````
rest:
  - resource: http://192.168.178.64:5000/api/report/da/vandaag_en_morgen
    verify_ssl: false
    scan_interval: 600
    sensor:
      - name: DA Price
        unique_id: da_price
        unit_of_measurement: 'euro/kWh'
        value_template: {{ (value_json.data[utcnow().hour].da_ex) | round(5) }}
        json_attributes:
          - data
  - resource: http://192.168.178.64:5000/api/report/consumption/vandaag_en_morgen
    verify_ssl: false
    scan_interval: 600
    sensor:
      - name: DAO Grid consumption
        unique_id: dao_grid_consumption
        unit_of_measurement: 'kWh'
        value_template: "{{ (value_json.data[now().hour].value) | round(3) }}"
        json_attributes:
          - data
  - resource: http://192.168.178.64:5000/api/report/consumption/vandaag?cumulate=1
    verify_ssl: false
    scan_interval: 600
    sensor:
      - name: DAO Grid consumption cumulatief
        unique_id: dao_grid_consumption_cumulatief
        unit_of_measurement: 'kWh'
        value_template: "{{ (value_json.data[now().hour].value) | round(3) }}"
        json_attributes:
          - data
  - resource: http://192.168.178.64:5000/api/report/production/vandaag_en_morgen
    verify_ssl: false
    scan_interval: 600
    sensor:
      - name: DAO Grid production
        unique_id: dao_grid_production
        unit_of_measurement: 'kWh'
        value_template: "{{ (value_json.data[now().hour].value) | round(3) }}"
        json_attributes:
          - data
````
Korte toelichting:
- **resource: http://192.168.178.64:5000/api/report/da/vandaag_en_morgen** verwijst naar de url-api waarmee je de data ophaalt van de gewenste sensor
- **verify_ssl**: false, voorlopig nog geen https
- **scan_interval: 600**: haal de data iedere 10 minuten op
- **sensor:**
    - **name: da_price** naam van de sensor in Home Assistant
    - **unit_of_measurement: 'euro/kWh'** de dimensie
    - **value_template: "{{ (value_json.data[now().hour].value) | round(5) }}"**<br/>
    de template waarmee de actuele waarde van de sensor uit de attributen wordt gehaald
    - **json_attributes:<br/>
          - **data** de lijst met waarden<br />

Kijk je in Home Assistant via Ontwikkelhulpmiddelen/Statussen en filter je bijvoorbeeld 
je sensoren op "da_", dan moet je zoiets te zien krijgen:<br/>
![Img_9.png](./images/Img_9.png) <br />
waarmee duidelijk is dat je de gegevens binnenkrijgt in Home Assistant en dat de aangemaakte sensor(en) werken.

### Presentatie van deze data in Home Assistant 
Je kunt op de jouw bekende wijze deze sensoren opnemen in allerlei entiteits kaarten,
maar nog mooier als je er met behulp van de apex charts grafieken van maakt.
Zie voor alle informatie: https://github.com/RomRider/apexcharts-card
Daar staat ook hoe je de software installeert en alleinfo over de configuratie-opties.
Voorbeeld:
<br/>
![Img_10.png](./images/Img_10.png) <br />
De configuratie van deze grafiek ziet er als volgt uit:<br/>
````
type: custom:apexcharts-card
graph_span: 48h
span:
  start: day
header:
  show: true
  title: Day Ahead Price vandaag en morgen
  colorize_states: true
  show_states: true
yaxis:
  - min: ~0
    max: ~0.2
    decimals: 2
series:
  - entity: sensor.da_price
    attribute: data
    name: Exclusief historie
    type: line
    curve: stepline
    show:
      in_header: true
      legend_value: false
    color: orange
    opacity: 1
    float_precision: 5
    statistics:
      align: start
    data_generator: |
      let td = entity.attributes.data;
      const tdrecorded = td.filter(td => td.datatype === 'recorded');
      return tdrecorded.map(row => {
              return [row.time_ts, row.da_ex];
            });
  - entity: sensor.da_price
    attribute: data
    name: Exclusief prognose
    type: line
    curve: stepline
    show:
      in_header: false
      legend_value: false
    color: orange
    opacity: 0.5
    float_precision: 5
    data_generator: |
      let td = entity.attributes.data;
      const tdexpected = td.filter(td => td.datatype === 'expected');
      return tdexpected.map(row => {
              return [row.time_ts, row.da_ex];
            });
  - entity: sensor.da_price
    attribute: data
    name: Consumptie historie
    type: line
    curve: stepline
    show:
      in_header: true
      legend_value: false
    color: blue
    opacity: 1
    float_precision: 5
    statistics:
      align: start
    data_generator: |
      let td = entity.attributes.data;
      const tdrecorded = td.filter(td => td.datatype === 'recorded');
      return tdrecorded.map(row => {
              return [row.time_ts, row.da_cons];
            });
  - entity: sensor.da_price
    attribute: data
    name: Consumptie prognose
    type: line
    curve: stepline
    show:
      in_header: false
      legend_value: false
    color: blue
    opacity: 0.5
    float_precision: 5
    data_generator: |
      let td = entity.attributes.data;
      const tdexpected = td.filter(td => td.datatype === 'expected');
      return tdexpected.map(row => {
              return [row.time_ts, row.da_cons];
            });
````
Voor de uitleg van deze instellingen verwijs ik je (voorlopig)naar de documentatie van de apexcharts:<br/>
```https://github.com/RomRider/apexcharts-card/blob/master/README.md```

---

## Terminal

### **Via je add-on**
Je kunt het programma draaien en testen via een terminalvenster op je laptop/pc. <br>
**Opmerking** Dit is echt voor gebruikers die weten waar ze mee bezig zijn.
Je krijgt hiermee toegang tot de krochten van Home Assistant en je kunt je installatie hiermee 
naar de x@x@$x$%x helpen.
Daartoe moet je je eerst toegang verschaffen tot het binnenste van de add-on.
Dat gaat als volgt:
 * eerst zet je in je profiel op Home Assistant de geavanceerde modus 
(advanced mode) aan. Je krijgt een waarschuwing: lees deze goed!
 * Daarna installeer je de add-on "Terminal en SSH:<br>
https://github.com/home-assistant/add-ons/tree/master/ssh
 * bij de instellingen van deze add-on:
   * vul een zelf te kiezen username en password in 
   * zet "weergeven in zijbalk" aan.
 * nadat de instellingen goed staan klik je op opslaan en opnieuw starten
 * je klikt dan op "Terminal" in de zijbalk
 * je kunt ook vanaf je laptop/pc het volgende commando geven in de lokale terminal invoeren:<br/>
    * ssh <username>@<ip-adres home asssistant>
    * daarna moet je alsnig het opgegeven wachtwoord invoeren
 * je krijgt dan in beide gevallen de shell-prompt van de ha-supervisor
 * je krijgt vandaaruit toegang tot day-ahead add-on met het volgende commando:<br/>
```docker exec -it add-on_<12345678>_day_ahead_opt bash```, waarbij je <12345678> 
vervangt door het id van de day_ahead add-on. Die id wisselt per ha installatie en vind je 
rechtsboven op de informatie pagina van de add-on.
 * tenslotte krijg je een prompt van een shell binnen de add-on:<br>
```root@94e386ba-day-ahead-opt:~/dao/prog#```. De code `94e386ba` is het id van het docker-image van de add-on. 
Dit id wisselt per installatie.
**Let op**: het hoofdprogramma draait al in de schedulermode als achtergrondtaak, 
dus start het hoofdprogramma niet nog een keer in de schedulermodus. Ook het dashboard (webserver) draait in de achtergrond.

### **Apart geinstalleerd**

Je kunt de software van het programma ook rechtstreeks kopieren van github en het dan op een linuxmachine of een windowsmachine met het linux subssyteem zetten en dan draaien.


Vanaf hier kun je gaan spelen met onderstaande commandos. <br>
Het hoofdprogramma start je met het volgende commando

`python3 day_ahead.py [parameters]`  
  
Start je het programma zonder parameters dan worden de databases "geopend" en gaat het programma in de schedulermodus.
Dan wacht het programma tot een opdracht uit de takenplanner (zie hieronder) moet worden uitgevoerd.<br>
Dus je moet een van de volgende parameters gebruiken:  

### **prices**<br>
Het programma haalt de day ahead prijzen op bij Nord Pool, ENTSO-E, Tibber of Home Assistant. Je kiest de bron met `prices.source_day_ahead` in `options.yaml`.<br>
Je kunt dit commando uitbreiden met een of twee extra datum-parameters: een start- en een eind datum. Laat je de tweede parameters achterwege dan wordt morgen als einddatum gekozen. Je kunt deze faciliteit gebruiken om een prijshistorie in de database op te bouwen.<br>
Format: `jjjj-mm-dd`<br>
Deze functionaliteit werkt alleen bij de bron easyenergy!<br>
Voorbeeld ` python3 day_ahead.py prices 2022-09-01 [2023-03-01]`
    
### **tibber**<br>
Haalt de verbruiks- en productiegegevens op bij tibber en zet die in de database. Dit commando kan met een extra parameter worden gestart namelijk een datum. In dat geval worden de verbruiksdata opgehaald vanaf de ingegeven datum.<br>
Format: `jjjj-mm-dd` <br>
Voorbeeld: `python3 day_ahead.py tibber 2023-02-01`

### **meteo**<br>
Haalt de meteorologische verwachting op bij Meteoserver.

### **calc**<br>
Voert de "optimaliseringsberekening" uit: 
* haalt alle data (prijzen, meteo) op uit de database <br> 
* berekent de optimale inzet van de batterij, boiler, warmtepomp en ev <br> 
    als `debug` als extra parameter wordt meegegeven dan wordt de berekende inzet niet doorgevoerd
* berekent de besparing tov een reguliere leverancier <br>
* berekent de besparing zonder optimalisering met alleen dynamische prijzen<br>
* berekent de besparing met optimalisering met dynamische prijzen <br>
* presenteert een tabel met alle geprognoticeerde uurdata <br>
* berekent een grafiek met alle geprognoticeerde uurdata en slaat deze op

### **calc_baseloads**<br>
Berekent voor 7 weekdagen de baseload en sluit deze op zodat deze kan worden teruggevonden
als bij de uurlijkse berekeningen daarvan gebruik gemaakt gaat worden (`baseload.calc: true`)
