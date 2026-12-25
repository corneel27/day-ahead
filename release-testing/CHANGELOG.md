# Changelog 刀 DAO
# Day Ahead Optimizer

# 2026.12.2.rc2
Fixed edge-case heating boiler in first intervals (reported by @KOETJE10)

# 2026.12.2.rc1
This is a big change with 
- Config V3 (= config version 3)
  - all in YAML format (options.yaml), no json anymore
  - secrets also converted to secrets.yaml
  - no more aliases, all spaces are replaced with _
  - tariffs are now grouped per date
  - reduced hours on batteries are defined as windows
  - full seamless migration to v3: v2 config is backed up and the secrets.json and options.json stay in place, making a rollback easy
  - atomic config save
  - switched to monaco UI editor (supports block-folding)
- a UI config editor:
  - Home Assistant entity id suggestions
  - field validation
  - field-search function

# 2026.12.1.rc1
Fix unbound error (reported by @JT)

# 2026.12.0.rc2

### New features and changes
Complete rewrite of the boiler-planning with more boiler starts inside the planning horizon.

### Fixes
- Cap the EV target to what fits before the ready time also when the EV is away or not plugged in. (reported by @DaBit)
- Correct timeshift and dimension of Openmeteo forecast (thanks @dewi-ny-je)
- Sort raw DataFrame to prevent excessive memory usage (thanks @Balk)
- Fix EV switching costs at the start of the planning horizon (thanks @wolter911)

# 2026.12.0.rc1

### New features and changes
- The solver of the mip-library is changed: was CBC now HIGHS. a new solver. In short this is why: 
  - Highs found faster a solution and 
  - Give less "NO_SOLUTION_FOUND".
- Implemented new extra source for meteo_forecast: openmeteo (Meteoserver is default)
- Implemented new extra source for meteo_history: openmeteo (Knmi is default)
- The calculation of "minimize consumption" is changed. When you choose for "minimize consumption" a extra "weight" (W) is introduced (flex setting, default 10 euro/kWh).  
For the optimization calculation every kWh that will be consumed is accounted extra with that weight. The big advantage of this method is that this calculation only needs to be 
executed once. Until now two or sometimes three optimizations needs te be executed.
- complete rewrite of boiler planning, now more than one planning is possible with exended horizon
- added temperature correction of the boiler-cop (similar to cop-correction of heatpump)
- For Home Assistant add-on access, set `homeassistant.address` to `http://supervisor` to use the Supervisor API and its automatic token. If your add-on setup used a legacy `ip port: 8123`, omit the port from this address. For a direct Home Assistant connection, set its URL and an explicit `homeassistant.hasstoken`.
- Multi-string solar configurations now use a capacity-weighted circular mean for their combined azimuth, correctly averaging directions across 0° north. ML retraining needed.

### Fixes
- when the very first interval of a calculation is not one quarter or one hour the baseload in that period was wrong calculated
- catch error when there are no predicted prices in db and extension > 0
- warning when ready-datetime in HA is in the past
- wrong planning of boiler in the "predicted prices periode"
- when there are gaps in pv-sensor-data in the ml-training period these gaps were accounted for "0", this is corrected (reported by @tinka and @HedzerHA))
- refactor missing records handling (reported and pr from @balk)
- updates of several used modules
- Read HA energy statistics from the sum column across meter resets (thanks @dewi-ny-je)
- set neg baseload-values to 0 and set warning in logging

# 2026.11.0.rc2
This is the last testrelease before the next stable release (unless some finds an error that must be fixed and tested).

## Fixes
Fixed dt-error in several report/api requests

# 2026.11.0.rc1
## Changes
- Implemented ha_epex_spot as day ahead source (via generic ha-datasource)
- Further implementation of CI/CD (thanks @Dogooder)
- Speed up runs and PNG generation (thanks @dewi-ny-je)
- Make cop of your hp dependent of the outdoor temperature (thanks @llevering)

## Fixes
- Heat pump curve adjustment is also performed when no heat is needed
- Fixed dst-issues in grid-reports and api get pv_ac/pv_dc
- updates of several modules

# 2026.10.0.rc2
## Breaking change
The scheduler task for retrieving predicted prices is renamed to: **get_predicted_prices**
and works now
## Changes
- Fix error calculate distance to weather station (reported by @buiter)
- Fixed error in the graph "not optimized": consumption and production in the "not predicted part" where in kWh this is changed to kW.
- Make the degree-days base temperature (stookgrens) configurable (thanks @voogel)
- Validate and load the json before storing it: prevents DAO from crashing (thanks @storeman)
- Introducting of Ruff as linter (@thanks @Lasoul) 
- Heat pump (power mode): size blocks from hours needed, not hours available (thanks @llevering)
- clean-up and centralication of task (with aliases) now rest-api works again (thanks @storeman, reported by @Dabit)
- added .devcontainer to help development on system with VS (see DEVELOPMENT.md, thanks @Lasoul)
- added jeroen_nl (jeroen.nl) as source for predicted prices
- update several python modules

# 2026.10.0.rc1
## Changes
- The new V2 UI from @storeman is now the default user interface
- @Dogooder has build new CI-testsuite which runs on GitHub. This prevents that during the development old errors return or most of new introduced errors are detected and repaired.
- We started with the expansing of the calculation horizon.
In this release we make a first step in the realization of that. 
In this version you can:
  - retrieve predicted prices up to 96 hours beyound the epex-spot horizon
  - retrieve the needed meteo-data from meteoserver (model gfs)
  - perform a calculation up to 96 hours beyound the epx-spot horizon<br>

  Be aware that in this release the following parts are not adjusted yet and don't give the expected results:
  - the planning of the boiler: only one heating session is planned in. We are working on a new boiler-model with more heating-sessions in the planning period.
  - the planning of the ev: still "old style".  This will become more sofisticated with the possibility to configure a minimum SoC (with datetime) and planning will be allowed when "away" or "unplugged"
  - the planning of the hp: there wil become a rolling window (the length will be configurable, depending on the cooling rate and your comfort demands)
  - there is the possibility to encounter errors in the calculation results. We encourage you to find and report these errors.

  There is seperate configuration topic about this new feature available in the Wiki: https://github.com/corneel27/day-ahead/wiki/2.-Installatie-en-basis-configuratie#berekeningshorizon-uitbreiden

- Added option to config an offset (in seconds, default 10) to start tasks in the scheduler earlier (because of the timeoverhead of starting tasks)
- You can get the EV planning as text in ha (thanks @jeroenribbink)

## Fixes

- Improve MariaDB HA statistics query performance with portable filtering (thanks @lasoul)
- Fix/keep changes on saving configuration with json format errors
- Get day-ahead prices from nordpool/tibber through loop and moved arguments to correct place
- Fix battery graph crash with more than one battery
- Extra clearification of the use of "cost_supplier_production" (reported by @dingo35)
- Fixed error in config of CO2-intensity sensor and the calculations with it (reported by @steynovich)
- update of several python-modules

# 2026.9.1.rc1
- removed us of pipe, let the child inherit the scheduler's stdout/stderr: (#812)
- added git and nano to installed packages
- corrected finish day_ahead.py on arm64 to prevent crash with error -4

# 2026.9.0.rc2
Fixed error when getting flex-value from HA (reported by $tomvandepoel3)

# 2026.9.0.rc1
- Moved the runs of scheduler-tasks to a separate process, SIGABRT in CBC killed the scheduler (reported by @tomvandepoel3)
- Added wget to succeed a local build of miplib (reported by @stat)
- Corrected the "internal server error" when api called with period "vandaag", "morgen" or "vandaag_en_morgen"

# 2026.8.0.rc8
## Breaking change
Users with a seperate container (no HA app/addon)change your pull command:
`docker pull ghcr.io/corneel27/dao:testing`

Changes:
- update workflows for (test)build images, packages are now oci-compliant
- update several python modules
- Add `battery_next_action` output for standby/sleep automation
- Route CBC's native solver output into the logger


# 2026.8.0.rc4

- rc4: Fixed error in app/docker entry
- rc3: Fixed 2e error in watchdog
- rc2: Fixed error in watchdog 
Fixes rc1:
- Reload changed config for reports (changed watchdog.sh to restart scheduler and reload workers webserver)
- fixed error if boiler setting gives no optimization room to DAO (setpoint - hysterese <= heating_allowed_below)
- Fix: UI flickering in dark mode (UI V2)
- Fix: exception on Reports V2 with no ha-sensors to get data from
- Fix: icon font on relative path
- Updated several python modules

# 2026.7.0.rc2

A number of found issues in rc1 are fixed:
- the combination of Instant start and a very tiny window from entity_ready_datetime 
from home assistant could let the CBC solver crash.
- Also the entity_ready_datetime still influenced the amount to charge at instant charge. Now it's behaving like described in the wiki.
- support light/dark mode
- fix legacy topnav on mobile
- rename run to tasks
- added date-picker on savings
- fix error reduce_power_low_soc/reduce_power_high_soc "SocPowerLimit"

# 2026.7.0.rc1

This release contains two big changes/improvements:
1. @storeman is started with the rewriting of the user-interface. 
You can find his proceedings with the menu-option "UI V2". It is mostly written in javascript.
2. @Dogooder has investigated and improved the mip-calculation of the ev-model of DAO. He also have build a test-suite
for the ev-module under certain stress-circumstances.
I thank both contributors for their great efforts!! <br>

The other changes in this release:
- when "stop_inverter" is not configured the calculated bat-power is now spread out over the hole interval.
- correct stop_omvormer when feedin > 0.0 (suggested by @Dogooder) 
- correct index error with reduce_power_low_soc and reduce_power_high_soc
- added multithread so it uses all available cores during mip-calculation (thanks @Dogooder)
- correct baseload calculation for machine usage (thanks @gijsstat)
- updates of several used python modules

# 2026.6.0.rc1
- Changed watchdog.sh: also restart scheduler when it crashes
- Changed boiler cop to FlexFloat (request from @hemertje)
- Fixed error loading EV when there is not enough time (reported by @PcFer
- Moved last print-statements to logging
- Added "share" to mapped directories (feature request from @DeadMetal)
- When missing measured data in "Solar"-report prognose-data is used(feature request from @MvdB1982)

# 2026.5.1.rc2
Fixed error writing grid values

# 2026.5.1.rc1
- updated several python modules
- fixed error when calculating baseload from sensors with Wh and MWh
- added ml_training_start_date for installations with changed configuration within past three years(feature request from @TheMystery)
- added optional switch_cost for charging the EV (=float, euro/switch change). <br>
All extra stops/starts (more than 2) will contribute to virtual penalty cost and so reduce the switch actions.
- added multiplier_consumption and multiplier_production to price-parameters(for users in Belgium)
- moved "entity_balance_switch" and "entity_grid_setpoint" from battery to grid


# 2026.5.0.rc2
- Added functional error message when missing price or meteo data (reported by @balk)
- Fixed key-error when started a run and logfile is not yet present (reported by @balk)

# 2026.5.0.rc1

### Fixes

- Updates for several python modules
- Correct typos in DOCS.md
- Changed boiler heating_allowed_below to flex-setting (reported by @Impossibl3)
- Fixed error logging during execution of a run
- Fixed typo "Battery" -> Machine in machines.py
- Added x-help-text with 0 W stages
- Changed typo meteo-attemps -> meteo_attempts
- Changed timeout hassapi to 10 sec.
- Converted ev "entity stop laden" -> "entity_stop_charging" (reported by @Darkwings)
- made boiler cooling_rate float and flexsetting (pr from tomvanterve)

# 2026.4.4.rc1
- Fix error closing pv_dc
- Fix error datepicker on android

# 2026.4.3.rc1
### Changes:
- Added flatpickr datetime picker in Home-menu (PR from @Doogooder)

### Fixes
- changed ev-ampere from integer to float
- Skip NaN values when persisting DB records
- Fix startup issue (PR from @simnet)

# 2026.04.2.rc1
Accept uppercase for entities

# 2026.04.1.rc1
Fix leaving startup after error in options.json

# 2026.04.0.rc3
### Changes
Belgian users can now use a nearby Dutch weather station for the solar (or wind) ml-prediction
# 2026.04.0.rc2
Fixed the error with the handling of the run-requests of the run-menu: no time limit (120 sec) but feedback

# 2026.04.0.rc1
### Fixes

- changed vat_production and vat_consumption from int-> float
- fix limitation of pv_dc-production when chargelimit =0 (reported by @thesaxofonist)
- replaced NaN in battery overview with blancs (reported by @rescla)

### Changes
- changed the handling of the run-requests of the run-menu: no time limit (120 sec) but feedback
- introduced the possibility to compile and use your own mip-binaries (see wiki: https://github.com/corneel27/day-ahead/wiki/2.-Installatie-en-basis-configuratie#installatie-zelf-gecompileerde-mip-binaries)

# 2026.03.3.rc5
In this release all the errors the testers found during testing are fixed.
Many thanks to all of them: great job.

### Breaking change
The ML model was extended to allow for windspeed in predictions. this means you have to retrain the ML models before running a calculation!

Before we go with this release to production/stable we will ask all the testers to run a new test.  
We hope we have tackled all the errors.
How to test: before installing this release: copy your old options.json (saved in `options_unversioned.json`) to options.json
Then install the new release (or when you allready have installed restart the addon/app)
Look in the logging off the app/addon if you see errors during the conversion.

Most important **changes** in the config/options.json:<br>

- all booleans are now noted as true or false: no "True" or "False" anymore.
- changed entity_avg_temp to entity_avg_outside_temp (reported by @f.welvering)
- removed "show_graph" from settings
- implemented windvelocity as feature variable for solar prediction
- (re)moved deprecated "entity stop victron" in favor of "entity stop inverter"

These errors are **fix**ed:
- defaults for battery low- (20%) and upper-limit (100%)
- default for ev "entity stop charging" (none) 
- boiler activate service mst have a value if boiler activate entity is set
- removed the requirement off stages from heating when adjustement is on/off
- when boiler_present = false or heating_present= false all the other settings are optional
- if scheduler active = true is not present it will be set to true

## Changes
# 2026.03.3.rc3
This release looks as a small release at the front-end, but in the back-end we are moving to gui-interface to fill in our settings.
This release is the first step in that direction.
The first step is that all our current settings are compared and validates with a model that is build of all possible settings.
Until now this model is only tested by @simnet and myself.<br>
@simnet is the great force and hard worker behind all these changes, all credits to him!
So we ask the testers before you install this update: 
1. make a backup of your "old" app (what in the old times was named "add-on")
2. make a backup/copy of your settings (options.json) if you forget that: DAO also makes a copy of your options.jon: options_unversioned.json<br>

Watch at the logging of the new app and if you find any "irregularities" tell us via tweakers or Github.
After installation there are a few new files in the app which are possibly interesting to read:
- DEVELOPER_GUIDE.md (in dao/prof/config) for developersand collaborators who want make new settings. 
- config_schema.json to validate the configurations
- SETTINGS.md a completely automatic generated summary of all possible settings 

One thing what also changed in this test-release:
The mip-library is updated to a new version; now we don't need the self-compiled binaries

# 2026.03.01.rc1
Fixed python pad

# 2026.03.0.rc6
- Fixed error when checking runtime hours heatpump and there no data (reported by @rescla)
- Fixed error and better warning when no data for actual soc level battery (reported by @tonvanboven)
- Fixed error when optional "entity calculated end" (machine) is not defined (reported by @Xelaph)
- Fixed error when hp-stages are not sorted ascending max_power (reported by @Mvdw)
- Fix error reduced hours with interval = 15min
- Update several python modules

# 2026.03.0.rc5
### New feature:
- Add Fast Forward and Fast Reverse to web interface Home page (PR from @tomvandepoel3)
- Improve error handling. Got "could not convert string to float: unavailable" exception without a reference to the problem HA entity. 
This change should help locate and fix such issues.
- All used data of the ml-training are output in debug-level of logging (take care much data!!)

### Fixes:
- Corrected logging when there are no data in wp-sensor(s)
- Fixed error when retrieving  wp-data (reported by @rescla)
- Fix error only supply zero's for missing sensor data of the solar inverter after the first record.

# 2026.03.0.rc4
Fixed error report/api with period "morgen"

# 2026.03.0.rc3
### Change
Changed entity hp heat demand from input_boolean (values "on"/"off" to input_select values "off"/"eco"/"max"(="on")

### Fixes
- Fixed error "reduce hours" with interval "1hour" (pr by @bramgradussen)
- Fixed error missing inverter values at the begin/end of period (@reported by @DaBit)
- Fixed error when reducing power during charging at high soc and during discharging 
at low soc, taken the mean value of the soc at the start and the soc at the end of the interval (reported by @bartzzz)


# 2026.03.0.rc2

- Fixed error with flex setting of "dc_to_bat max power" or "bat_to_dc max power" (reported by @DaBit)
- Fixed error not planning heatpump in first interval when not in run-mode (reported by @f.welvering)
- Missing hour-values (solar-inverters) are filled up by zero's (suggested by @DaBit)
- Fixed error when "-" is used in name of solar-devices (reported by @patrickvorgers and @Asclepius8)

# 2026.03.0.rc1
- Made optional battery settings "bat_to_dc max power" and "dc_to_bat max power" flex-setting (feature request by @DaBit)
- Reduce power during charging at high soc and during discharging at low soc (feature requests form @bartzzz and @arjenhiemstra)
- Made check 'optimal lower level" lower as "lower limit" (feature request of @mistral2)

# 2026.02.2.rc4
- Fix error in calculating heating window boiler
- Update python module pandas 3.0.0 -> 3.0.1

# 2026.02.2.rc3
- Fixed error in reports and api with interval "vandaag en morgen"
- Made boiler cooling_rate flex setting (feature request by @tomvandepoel3)
- Fixed negative predictions pv_dc (reported by @Dogooder)

# 2026.02.2.rc2
No changes

# 2026.02.2.rc1
- Update several python modules
- Adjusted the footer of the webpages (reported by steynovitch)
- Removed NaN-values from ml-preditions
- Fix error in reports (reported by @steynovich)
- Correct totals battery summary
- Fix error when period with minimum power is less than 1 minuut (reported by @Dogooder)
- Fix negative or small values >0 in ml-predictions when irradiance==0 (reported by @Dogooder)

# 2026.02.1.rc1
Add missing module tzdata

# 2026.02.0.rc2
### Breaking change
The file-format ofthe calculated model is changed (update of module pandas).
The ml_prediction works only after a new training of the models.<br>
### Changes:
Update several python modules

# 2026.02.0.rc1
Fix error api predict pv_dc (reported by @Dogooder)

# 2026.01.2.rc3
- Adjustments in documentation (#521, @storeman)
- Fix error calculation of pv-prognose in api should be done with ml_prediction if configured (reported by @Dogooder)
- Fix error when HA-sensor has unit_of_measurement="MWh" (reported by @itavero)
- Catched error when ml_prediction=true and there is no trained model: with warning-logging and use dao-prediction as fallback
- Fixed groupby-error with mysql(with "ONLY_FULL_GROUP_BY") and postgresql
# 2026.01.2.rc2
Fixed error in Wh-correction when no ha-data are present

# 2026.01.2.rc1
Correct sensordata from HA with unit_of_measurement="Wh" to "kWh"

# 2026.01.1.rc1
Fix error with space(s) in solar_name

# 2026.01.0.rc9
This version is identical to stable version 2026.01.0

# 2026.01.0.rc8
Fixed error check AWS (reported by @Kees Schilder)

# 2026.01.0.rc7
- Updated several python packages
- Update README.md, link to wiki: https://github.com/corneel27/day-ahead/wiki
- Implemented check op AWS (only AWS stations have irradiance data, reported by @steynovich)
- Fix error calculating charge-power "new style" (reported by @mirabis)

# 2026.01.0.rc6
Fixed not starting ml-training from run-menu (reported by @balk)

# 2026.01.0.rc5
- Fixed errors in solar-reports (reported by @balk and @Dabit)
- Fixed problem with managing battery with short periods (reported by @mirabis)

# 2026.01.0.rc4
Fixed solar report errors with missing radiation or measured solar data (reported by @Dabit and @balk)
# 2026.01.0.rc3
- Fixed error on first time running ml_training (reported by @simnet)
- Added "ml_predictions" and "entities sensors" to options_example.json
- Added "train_ml_predictions" to scheduler and options_example.json
- Dynamical change of dashboard menu after changing ml_prediction (no restart needed anymore)
- Fixed error with api_run.html (reported by @DaBit)

# 2026.01.0.rc2
Changed is_type() to buildin type()

# 2026.01.0.rc1
- Fixed error when there more entities for one solar device
- Fixed error when one solar_entity is not encapsulated in a list
- Solar device may have spaces in its name
- Added knmi weerstation to logging

# 2025.12.2.rc2
Fix start error web_menu

# 2025.12.2.rc1
## Breaking changes!!
### Read the following paragraphs **FIRST**
### Implementation ml prediction solar production

This is a first implementation of a ML prediction of solar-production.
The predictions are a first attempt but at the moment the accurancy is less or 
equal than the old predictions of DAO.

This product is a co-project of @simnet and @corneel27/kc27.

We will be glad if users of DAO wil test this feature, but be careull.
When you install this Release Candidate your DAO database will be changed 
and will not be useable anymore with versions of DAO prior 2025.12.2.

Our advice: make a copy of your "old" DAO-database (with sqlite this is easy) and 
make this accessable for the new rc; so the production version of DAO (2025.12.1) can go on.
For users with mysql or postgresql there are tools on internet to copy your data
to a sqlite-database (for mysql: mysql2sqlite, for postgresql look at his post where someone has documented his move 
from postgresql to sqlite: https://community.home-assistant.io/t/postgresql-to-sqlite-migration-moving-back-to-sqlite/764151)

For questions: ask on tweakers.

Our advice to test this rc:
1. Let your production version do his hourly/15-min jobs 
2. Install this rc with the following steps:
   - stop the addon if running
   - install the rc-addon in the way you are used to
   - copy the database from your production-version to the data-folder
   - adjust the database-settings of the da-database in your option.json
   - start the addon, the first start can take more time to make the necessary
   changes
   - look at add-logging for possible errors
   - zet in de scheduler `"active"="false"`, zodat de rc de productie niet in de wielen rijdt.
   
3. Make the following changes in your solar-settings:
4. ````  
   "solar": [
    { "name" : "woning",
      "ml_prediction": "true",
      "entities sensors": ["sensor.solaredge_woning_ac_energy_kwh"],
      "max power": 5,
   ````

Nadere toelichting:

- name must be present and unique in all your solar-device (also the pv_dc devices)
- ml_prediction is optional, when not present or "false" the "old" prediction of the solar production will be used 
- entities sensor: a list of one or more sensors which register the total production of this device. This information is used for training the ml-model.
- max-power: this is maximum power (kW-peak) of the device. This information is used to detect "outliers", before training the model.

5. Restart the addon
6. Now you can train the model.<br>
In the run-menu of the dashboard is an a new rule "ML-modellen trainen".
When you activate this rule: for devices with ml_prediction = True there will be a model calculated.
7. What happens:
   - in the dao-database meteo-data (measurements of radiation and temperature) of a nearby knmi station are retrieved and saved.
   - the first timethere will be data saved of 365 days (this cost more time). 
   The next time this data will be completed (if available).
   - From HA database the production data will be retrieved
   - then a model will be calculated
   - this model will be saved in your data-folder, so it can be used for prediction of your solar-production.
8. You get something like this in the logging:
```
2025-12-29 23:03:56 info: Day Ahead Optimalisatie gestart: 29-12-2025 23:03:56 taak: train_ml_predictions
2025-12-29 23:03:57 info: Er zijn knmi-data aanwezig tot 2025-12-28 00:00:00
2025-12-29 23:03:57 info: Er zijn geen aanvullende knmi-data beschikbaar
2025-12-29 23:04:09 info: Starting solar prediction model for woning training...
2025-12-29 23:04:09 info: Loading and processing data...
2025-12-29 23:04:09 info: Merging weather and solar data...
2025-12-29 23:04:09 info: Merged dataset: 4604 records
2025-12-29 23:04:09 info: Date range: 2024-12-29 08:00:00+00:00 to 2025-12-27 15:00:00+00:00
2025-12-29 23:04:09 info: Detecting outliers...
2025-12-29 23:04:10 info: Outliers removed: 90 (2.0%)
2025-12-29 23:04:10 info: Clean dataset: 4514 records
2025-12-29 23:04:10 info: Training samples: 3611
2025-12-29 23:04:10 info: Testing samples: 903
2025-12-29 23:04:10 info: Tuning hyperparameters...
2025-12-29 23:04:20 info: Best parameters: {'learning_rate': 0.05, 'max_depth': 6, 'n_estimators': 100, 'subsample': 0.9}
2025-12-29 23:04:20 info: Training final model...
2025-12-29 23:04:20 info: Model training van woning complete
2025-12-29 23:04:20 info: Model saved to: ../data/prediction/models/woning.pkl
2025-12-29 23:04:20 info: Training MAE: 0.1150 kWh
2025-12-29 23:04:20 info: Testing MAE: 0.1520 kWh
2025-12-29 23:04:20 info: Training R²: 0.9673
2025-12-29 23:04:20 info: Testing R²: 0.7891
2025-12-29 23:04:20 info: Sorted features:
2025-12-29 23:04:20 info:   1. irradiance: 0.738
2025-12-29 23:04:20 info:   2. quarter: 0.158
2025-12-29 23:04:20 info:   3. month: 0.045
2025-12-29 23:04:20 info:   4. hour: 0.042
2025-12-29 23:04:20 info:   5. temperature: 0.009
2025-12-29 23:04:20 info:   6. day_of_week: 0.008
2025-12-29 23:04:20 info:   7. season: 0.000
```
9. In the dashboard is an extra-menu-option available: **Solar**
Here you can view the effectivity of your calculated model:<br>
In text:<br>
![solar_table.png](https://github.com/corneel27/day-ahead/raw/main/dao/images/solar_table.png)<br>
With a graph:<br>
![solar_graph.png](https://github.com/corneel27/day-ahead/raw/main/dao//images/solar_graph.png)

# 2025.12.1.rc1
- Fix error calculating number of heat-blocks heatpump (on/off, reported by @sailor_dg)

# 2025.12.0.rc8
- Reduce number of blocks with low "min_run_length"
- Fix error implementation "reduced hours" for "15min" interval (reported by @CrazyHenk44)
- New line in logging with planned start- and end-time of charging ev (feature request @diamanten)
# 2025.12.0.rc7
- Fixed too much run-hours heatpump for on/off adjustment (reported by @sailor_dg)

# 2025.12.0.rc6
- Log warning when degreeday - factor is less than 0.1 kWh/K.day (reported bij @DaBit)
- Fixed error when heat-demand is less than lowest day-production (reported bij @DaBit)
- Fixed error when heat-demand is 0 kWh-th
- Log warning when calculated power from Home Assistant is more than 50 kW-e (reported by @lievering)

# 2025.12.0.rc5
- Made boiler setting "heating allowed below" flex setting
- When boiler_act_temp is below lower limit (=setpoint - hysterese) direct heating will be activated.

# 2025.12.0.rc4
When calculated heatpump hours is more than 80% of the available hours: the configured  "min_run_length" will not be respected

# 2025.12.0.rc3
Fixed issue with heatpump when no heat is required (reported by @sailor_dg)

# 2025.12.0.rc2
- Fixed several issues heatpump and boiler
- Implemented min_run_length heatpump voor power-adjustment
- Configured energytaxes for 2026 in options_start.json and options_example.json

# 2025.12.0.rc1
- To prevent startup-error in DAO-container: deleted "set_last_activity" from init scheduler
- Fixed error minimal_run_length with on/off adjustment heatpump
- Fixed potential index-error boiler-module 
- Prevent scheduling extra consumption boiler after heating boiler
 
# 2025.11.2.rc4
Fix boiler calculation: take heat content into account

# 2025.11.2.rc3
- Fix several boiler errors
- Fix heatpump errors
- Debian base 9.1.0 

# 2025.11.2.rc2
Fix notification error

# 2025.11.2.rc1
## Fixes
Fix heatpump-error: calculation heat needed next day
Fix error boiler: take low production-prices error into calculation
## New
Implement setting for soc penalty when soc below optimal soc level


# 2025.11.1.rc5
- upgrade python numpy-module
- upgrade debian-base

# 2025.11.1.rc4
Changes in "heatpump":
- maximization of the total heat to produce to prevent "no solution"
- extra logging heatpump

# 2025.11.1.rc3 

- Fixed error with heatpump and heatpump-boiler with on/off adjustment
- Fixed error with on/off adjustement and not configured power-entity
- Fixed apparmor.txt for network-access 

# 2025.11.1.rc2
Fixed calc error

# 2025.11.1.rc1
 Fixed report errors

# 2025.11.0.rc1

- Respect minimal run length heatpump in hours with 15min-interva
- Suppress resource warning "unclosed database in sqlite3.Connection"
- Fix sorting-error mysql prices
- Fix error loading ev with too much power and exceeding grid-maximum (reported by @sMoKeFiSh)
- Update errors in DOCS.md

# 2025.10.6.rc2
Correct time-error with transition day light saving

# 2025.10.6.rc1
- Added extra check missing price-data, error-logging and stop calculation (idea from @balk)
- Extra check op "plugged in" and "home" for warning "te weinig tijd"
- Correct wrong pv->dc calculation
- Added mapping for "Aan" and "Uit" for "entity set operating mode" (thanks @CopyCatz)
- Moved remote resources for webpages to local (thanks @simnet)
- Updated several used pyhton-modules

# 2025.10.5.rc6
- This version is identical with production version 2025.10.5
- Updated several used pyhton-modules (cryptography, numpy)

# 2025.10.5.rc5
Fixed error allowed max gap

# 2025.10.5.rc4

- Added "max gap" (flex setting),see  DOCS.md
- Added logging "Rekentijd" in sec
- Fixed error when planning wp-hours with 15min interval (reported by TomKuipers1983)
- Fixed error when calculating "stop invertor" with 15min-interval

# 2025.10.5.rc3
- Fixed error when boiler is heated by heatpump
- Fixed typo (extra space) in warning "Geen oplossing"
- Fix error planning ev when planning window is too small

# 2025.10.5.rc2
Fixed error planning ev last hour with 15min prices (reported by @dabit)

# 2025.10.5.rc1
Changed:
-   implemented **flex setting** of settings:<br>
    - direct via your settings
    - indirect from HA via an entity in your settings<br>
More info in DOCS.md
- made degree_days_factor, boiler_setpoint, boiler_hysterese and strategy flex setting
- corrected output of hp with less than 8 stages
- added meteo parameter: wind-snelheid
- fixed error second graph
- support voor machine consumptions sensors

# 2025.10.4.rc7
Deze versie is identiek aan de productieversie 2025.10.4 en bevat
geen wijzigingen t.o.v. versie 2025.10.4.rc6

# 2025.10.4.rc6
- Changed scheduler: there can be more one task planned at a minute (but with different keys!)
- Changed order of graphics: consumption and production are set on top of other categories
- Added `switch entity` to boiler (alternative for activate entity)
- Several python-modules are updated

# 2025.10.4.rc5
- Added environment variabels to .bashrc 
- Update releasetesting build.yaml to 8.1.3

# 2025.10.4.rc4
Debian base image to version 8.1.3 for arm64

# 2025.10.4.rc2
Debian base image to version 8.1.3
Added environment - variabels to .bashrc

# 2025.10.4.rc1
- Fix format error
- transition to debian 13 (trixie) base-mages
- python version 3.13 (was 3.11)
- new generic binaries for amd64 and aarch64
- possibility to compile and activate binaries for own processor

# 2025.10.3.rc1
This version is similar with 2025.10.3 in the stable-channel.<br>
Fixes:
- Fixed errors when there are no pricedata at 13:00
- Fixed ZeroDivisionErrors

Know issue:
- The forecast in the reports still nog good working
# 2025.10.2.rc1
This version is similar with 2025.10.2 in the stable-channel.<br>
Fixes:
- Fixed index-error when saving soc-forcast
- Fixed error using other landcode
- Fix error getting 15-min prices from Tibber

Know issue:
- The forecast in the reports still nog good working

# 2025.10.1.rc1
This version is similar with 2025.10.1 in the stable-channel.<br>
Fixes:
- deleted max_seconds limit
- max_mip_gap set to 0.005 (was 0.001)
- added logging.debug of hass/api/config
- fixed divide-zero error when production or consumption are 0.0
- when no country is configured in HA, "NL" is assumed
- "api/report/da/vandaag" and "api/report/da/vandaag en morgen" present data with the configured interval
- added documentation about the interval-setting to DOCS.md

Know issue:
- The forecast in the reports still nog good working

# 2025.10.0.rc1
This version is similar with 2025.10.0 in the stable-channel
- Fix error with storing forecast (there was no timezone-correction)

Know issue:
- The forecast in the reports still nog good working

# 2025.9.1.rc7
- Fix error (Signal SIGSEGV caught) in rc6 on x86 (arch=amd64) machines

# 2025.9.1.rc6
- Maximised the calculationtime to 20 sec, the accuracy to 0.005 euro (whichever comes first)
- Fixed issues with boiler with 15min-interval

Known issue:
- the prognoses in the reports and the savings are incorrect

# 2025.9.1.rc5
- Fixed format-error when loglevel=debug
- Set max of y-as for soc to 102%: when soc=100% the line is visible
- Extra information in the logging (level info) for control of the calculation of the profit
- Fixed error with wrong calculation of the consumption after optimization (reported by @Mirabis)

Known issue:
- boiler module does not calculate well

# 2025.9.1.rc4
- Fixed error calculation/presentation "time needed" charging an ev
- Fixed error calculating "savings"-reports

# 2025.9.1.rc3
- Fixed error with postgresql da-database
- Fixed optimalisation-error on amd64 machines

Known issues:
- boiler module does not calculate well
- saving-reports generates "internal server error"

# 2025.9.1.rc2

- Fixed error when saving prognoses in the exact 15min time
- Added logging of free/used memory in logging on level "debug"
- Added support of getting 15min-prices from Tibber

# 2025.9.1.rc1

### **The release candidate with support of 15min-interval of prices**
**Important**: read this first!<br>

**Interval**<br>
This release supports two intervals: 1hour and 15min
You make your choice in the settings, put in your settings somewhere in the root the setting:<br>
"interval": "1hour" or "interval": "15min", 1hour will be default when you make no intervalsetting

**source prices**<br>
At the moment only Nordpool supports 15min prices.<br>
If you don't want trouble: make nordpool your price-source.

**boiler**<br>
The boiler part is completely redesigned and (in my opinion) become better.
The (thermal and financial) value of the boiler at the beginning and the end of the calculationperiod si taken into account. 
For every interval the electricity consumption for reheating is calculated and thee best fitting will be choosen in the algortime.

**test**<br>
If you want to test with 15min-interval, these are the steps to take:
- don't use your test-addon as production-addon, there can be errors: I hope you find and report them
- choose a seperate da-database for the test-addon (sqlite will do perfect) 
- deactivate (=delete) the row(s) in your scheduler-settings that calculate every hour
- set your interval to "15min"
- get the meteo
- set nordpool as your prices-source
- get day-ahead prices for today and tomorrow
- make your calculation with debug: check the graphs and the log
- you can change the interval between 1hour and 15min and compare
- when you get the prices: take care that interval=15min
- when you are confident with the results: make a calculation without debug
- last but nog least: report your experiences on tweakers (preferred) or on github.

**Know issues**
- the consumption with 15min interval is higher than with 1hour interval
- also other results are different for interval=1hour and interval=15min. Who can help me to figure this out?
- the prognoses-parts of the reports are wrong 

It is my objective to bring a production release before September 20th (I will be absent for about a week).  

# 2025.9.0.rc1
Fix error api prognose pv_dc

# 2025.8.1.rc5
Zelfde als productie versie 20258.8.1
- small corrections in DOCS.md

# 2025.8.1.rc4
- You can configure the meteo-model for your data (option, default **harmonie**) 
- You can configure the max number of attempts (option, default 2)<br>

More info in DOCS.md

# 2025.8.1.rc3
Fixed index-error when more than one batteries are used (reported by @PSMGoossens)

# 2025.8.1.rc2
- Improved graphical presentation received meteodata
- Improved logging getting meteodata

# 2025.8.1.rc1

- Fixed error handling getting meteo-data
- Clear graph with the new meteodata
- Retry once if no meteodata recieved

# 2025.8.0.rc2
- Clear error message when no data present from Nordpool 
- Supplement documentation instant start

# 2025.8.0.rc1
Fixed report error second ev (reported by @DaBit)

# 2025.7.4.rc3
Fixed name-error

# 2025.7.4.rc2
- Implemented instant start for boiler and machines
- Energy needed to charge ev limited op 0 kWh as minimum
- Correct error exceeding max grid power in partial first hour (reported by @sMoKeFiSh)
- Fixed error logging planning second ev (reported by @DaBit)

# 2025.7.4.rc1
- Only draw consumption/production of configured devices.
- Implemented instant charging electric vehicle(s) (see DOCS.md) 

# 2025.7.3.rc2
- Changed calculation of baseloads to omit NaN
- Timeout webpage set to 120 seconds

# 2025.7.2
Fix error in api-calculation prognose pv_dc

# 2025.7.1.rc3
Extra logging op debug-level tijdens berekening baseloads.

# 2025.7.1.rc2
Fixed error get_meteo when solar is configured with strings (reported by @Mirabis)

# 2025.7.1.rc1

Introduction for support of more strings in pv-inverters.<br>
See DOCS.md

# 2025.7.1
Implemented the use of more han one string on one inverter or mppt.<br>
With backward compatibility!

# 2025.7.0

# BREAKING CHANGE<br>support stops for i386 
Machines with i386-processor will not be supported anymore.<br>
Some necessary modules (o.a. cryptography) are not available for the i386 architecture.<br>
There are a few users with this processor (5 of ca 200).
Please look out for another machine with an amd64 or aarch64 processor (perhaps a separate Docker-container on your NAS).

Other changes:
- Added cryptography to requirements.txt
- Updated several python-modules (dependabot)
- Users with postgresql-database get a message when timezone differs from local timezone.

# 2025.6.2
- Introduction new buildsystem (thanks @simnet)
- Repair vat delivery -> vat consumption, vat redelivery -> vat production

# 2025.6.1
Fixed error with api-call for data with parameter "cumulate=1" (reported by @konehead and @simnet)


# 2025.6.0

## Breaking changes
1. The calculation of the cost and profit with a "regular" energy-supplier is removed.
So you can remove the corresponding settings:
````
    "regular high" : 0.40,
    "regular low" : 0.35,
    "switch to low": 23,
````

2. The terms "delivery" and "redelivery" will be exchanged for the more commonly used terms **consumption** and **production**.
This will be done with backwards compatibilty, so you can use the old names, but you get a warning in the logging.
These are the new settings with the new names:
````
    "energy taxes consumption": {
      "2022-01-01": 0.06729,
      "2023-01-01": 0.12599,
      "2024-01-01": 0.10880,
      "2025-01-01": 0.10154
    },
    "energy taxes production": {
      "2022-01-01": 0.06729,
      "2023-01-01": 0.12599,
      "2024-01-01": 0.10880,
      "2025-01-01": 0.10154
    },
    "cost supplier consumption": {
      "2022-01-01": 0.002,
      "2023-03-01": 0.018,
      "2024-04-01": 0.0175,
      "2024-08-01": 0.020496
    },
    "cost supplier production": {
      "2022-01-01": 0.002,
      "2023-03-01": 0.018,
      "2024-04-01": 0.0175,
      "2024-08-01": 0.020496
    },
    
````
   The **cost supplier** values above are for Tibber so please adjust if you have another supplier.

3. The calculation of the total volume of consumption and production (and the tax refund) in the current contractperiod with your provider is removed.
You must set your tax refund value by yourself with the setting : **"tax refund" : "True"** whether the energy tax will be refund or not.

4. The graphics of the prices are adjusted. You can now set the following graphs on or off:
````
    "prices consumption": "True",
    "prices production": "True",
    "prices spot": "True",
    "average consumption": "True"
````
The "prices production" are only relevant if they differ from "prices consumption".
When you set both "True" and the values are equal, they will be plotted over each other.

5. The VAT (BTW) is now divided in two categories "vat consumption" and "vat production" and so are the settings:
This is done for the Belgian users of DAO wich have a different vat for redelivery but also for the future when tax refund and possible also vat refund 
will stop.<br>
To keep it backwards compatible the following logic is implemented:
   - when "vat consumption" is not found: "vat" will be used
   - when "vat production" is not found: "vat consumption" will be used and when that is not found "vat" will be used. <br>

   It is recommended for the future to change your settings now.<br>
  For instance:
````
    "vat consumption": {
      "2022-01-01": 21,
      "2022-07-01": 9,
      "2023-01-01": 21
    },
    "vat production": {
      "2022-01-01": 21,
      "2022-07-01": 9,
      "2023-01-01": 21
    },

````
6. The term **ip adress** in the settings for connecting your Home Assistant machine is deprecated.
Use the generic term **host** for it in the future (feature request of ebbz)

## New features 
- Introduction of a new optional setting for your solar strings (ac and dc):
  **max power**. With this setting (in kW) you can cap the power of your pv-string with the max power of your inverter(s) (feature request)
- Extend the result of the api-call for pv_ac and pv_dc (the last one is new) when invoked with the period "vandaag_en_morgen".
Therefor the period of getting meteo-data is enlarged until 96 hour from "now" (feature request Torch1969 e.a)

## Other changes
- Fixed calculation error when boiler set temperature is lower then boiler actual temperature (reported by timenator)

# [V2025.5.0]

- Start with a pre-builded repository on Github (thanks to bvw)
- Introduction of a check on "last invoice", warning when more than one year ago.
- Fix Dockerfile for build error Pillow library
- Corrected VAT-calculation when calculating the profit during the DAO optimal-calculation (reported bij bvw)
- Fix heatpump planning: when heat_demand-entity is false there will be no heat-pump power calculated in the first hour (reported by bvw)
- Fixed errors planning machine when planning calculation is in the previous planned period (reported by @sjampeter)
- Fixed error and show error-message when no entities are configured for setting the calculated planning of a machine in HA (reported by llevering)
- Fixed error with postgresql during reporting of balance and calculation of baseloads (reported by @balk77)
- Fixed error not switching off pv-switch with negative prices with more than one pv-string

# [V2025.4.2]

- Fixed futurewarning dataframe (reported by @Torch1969)
- Fixed error when deleting an image/log and deny or cancel confirmation (the item was deleted) (reported by @Bravo)
- Fixed error when calling api with data for **base** (=baseload) (reported by @Torch1969)
- Adjusted documentation of the api-call
- Fixed error planning machine when planning exceeds 24:00/0:00 barrier (reported by @sjampeter)
- Fixed error when more than one EV is configured (reported by @DaBit)
- Fixed error when generating \Reports\Balans (reported by @Torch1969)

# [V2025.4.1]
- Fixed error with postgresql during reporting of savings (reported by @balk77)
- Fixed planning error when calculating the planning of a machine during the planning window (reported by @bvw)

# [V2025.4.0] 

### BREAKING CHANGE
- Fixed the error (two hours too late) in the timestamp in the result-records from api/report-calls<br>
- The optional parameter "expected" isn't used anymore
The records now have a different structure:
  - the attributes "realised" and "expected" are now in the record as **datatype**
  - the attribute "time" now has a string presenting the date and time of the startmoment of the record
  - the new atribute "time_ts" present the date and time as a timestamp in milliseconds.
  - for instance a record of the price-info:
  ```
  {
  "message": "Success",
  "data": [
    {
      "time_ts": 1743890400000,
      "time": "2025-04-06 00:00",
      "da_ex": 0.07045,
      "da_cons": 0.23290806,
      "da_prod": 0.23290806,
      "datatype": "recorded"
    },
    {
      "time_ts": 1743894000000,
      "time": "2025-04-06 01:00",
      "da_ex": 0.061,
      "da_cons": 0.22147356,
      "da_prod": 0.22147356,
      "datatype": "recorded"
    },
    .....
  ```
  - for instance the data-structure for a consumption request:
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

<br>
<br>

**Other fixes:** <br>
- Fixed warning when getting prices from Nordpool for a day with changing to/from daylight saving <br>
- Fixed warning when calculating optimization for a day with changing to/from daylight saving

# [V2025.3.1] 
- Fixed error: no version-info when rendering api_run.html
- Fixed error when using sqlite for Home Assistant database during generating reports
- Fixed time error, when calling api-report over long periodes

# [V2025.3.0] 
- Fixed error when one use postgresql and get prices from Nordpool
- Fixed error when no co2-sensor is configured in the settings
- Introduction of new reports of **Savings** when you use one or more home baterries:
  - consumption (most of the time this saving wil be negative, because the use of the battery cost energy)
  - cost
  - CO2-emission; only available when you have activated the integration **Electricity Maps** 
  and when you have configured the sensor CO2-intensity in your settings
- All reports of CO2-emissions are restricted till the current hour, because the sensor CO2-intensity
only have values till the current hour. You cannot use the checbox "met prognose" and also the periods "morgen"
and "vandaag_en_morgen" are deleted.
- Introduction of generic calculating routines. With these routines new reports can easily be programmed.
In the near future the calculation of all reports will based on these routines.
- Introduction of a new type of graph (Waterfall-type) to present calculated savings.
For instance:
 ![saving_cost_graph.png](images/saving_cost_graph.png) <br />


# [V2025.2.0] 
- Fixed error calculating historic consumption and production since last invoice day
- Fixed error calculating baseload and balance with no/zero values sensor growatt inverter
- Better log and notification of errors, warnings and exceptions, also when you use a notification entity
- Correct a few typos in DOCS.md (o.a. homeassistant_v2.db -> home-assistant_v2.db)
- Time correction of one hour in meteo-data is removed

# [V2025.1.3] 
- Fixed "no optimal solution" when no zero-power stage is configured with a battery
- Implemented calculation and report of CO2-emission (see [DOCS.md](https://github.com/corneel27/day-ahead/blob/main/dao/DOCS.md#co2-emissie))
- Fixed year with copyright/license

# [V2025.1.2] 
- Fixed errors when postgresql db-engine is used
- Fixed error calculating report/balance with period "vorige maand"

# [V2025.1.1] 
Fixed errors when consumption-data in last contractyear could not be calculated.

# [V2025.1.0] 
- Fixed error saving prognoses with postgresql database
- Fixed error getting history consumption data: also data in ha-db are taken in account
- Optimum low level for the battery is back again
- When choosen for strategy "minimize consumption", there was sometimes "no solution",
this is corrected

# [V2024.12.3] 
Fixed error getting battery limits when no battery is configured

# [V2024.12.2] 
Fixed typo in utils.py

# [V2024.12.1] 
Fixed error: cycle costs (last) battery were not taken into account

# [V2024.12.0] 
# LET OP
De energiebelasting wijzigt per 1 januari 2025.<br>
Neem deze over van onderstaande lijst in je instellingen:<br>
```
    "energy taxes delivery": {
      "2022-01-01": 0.06729,
      "2023-01-01": 0.12599,
      "2024-01-01": 0.10880,
      "2025-01-01": 0.10154
    },
    "energy taxes redelivery": {
      "2022-01-01": 0.06729,
      "2023-01-01": 0.12599,
      "2024-01-01": 0.10880,
      "2025-01-01": 0.10154
    },
```
# Breaking change
There is an extra optional parameter when calling an api-report: **expected**.<br>
When you call the api without `expected` or `expected=0` (default value) then only **recorded** values 
are reported and the expected part of the json-result will be empty.
When you call with the parameter `expected=1` then the expected values are reported in the expected 
part of the json-result.<br>
For periods with the interval "hour", there will be no change.
But for periodes with the interval "day" or "month" this can lead to new results. 
For instance when you call the api for period "deze_week", without the parameter "expected" you get this result:<br>
```{ "message":"Success", "recorded": [{"time":"2024-12-02 00:00","value":36.7450000558},{"time":"2024-12-03 00:00","value":19.1840000708},{"time":"2024-12-04 00:00","value":36.8009995644},{"time":"2024-12-05 00:00","value":19.7590002147},{"time":"2024-12-06 00:00","value":43.3299993972},{"time":"2024-12-07 00:00","value":24.9570001736},{"time":"2024-12-08 00:00","value":6.462}], "expected" : [] }```<br>
But when you call it with "expected=1" then you get:<br>
```{ "message":"Success", "recorded": [{"time":"2024-12-02 00:00","value":36.7450000558},{"time":"2024-12-03 00:00","value":19.1840000708},{"time":"2024-12-04 00:00","value":36.8009995644},{"time":"2024-12-05 00:00","value":19.7590002147},{"time":"2024-12-06 00:00","value":43.3299993972},{"time":"2024-12-07 00:00","value":24.9570001736}], "expected" : [{"time":"2024-12-08 00:00","value":14.282395}] }```<br>
The total consumption of "2024-12-08" is now mentioned in the expexted part, because a part of the consumption is expected.

# Other changes
- "optimal lower level" is not used anymore: it was too difficult and too complex to understand and
didn't give enough good results
- The calculated cycle costs  are (per battery) logged (level info).
- There was a general error in api-calls, fixed.
- There is an error reported in a api-call: `http://<ip-adres>:5000/api/report/cost/deze_maand`. <br>This error is fixed?
- Fixed error api call "netto_cost"
- Scheduling of boiler can be postponed via a ha-entity
- when boiler is heated bij the heat pump for room-heating then there can only be "one" heating 
function in an hour, therefore is a new setting introduced in the boiler-section: "boiler heated 
by heatpump". This setting can be "True" or "False"
- the code is brought inline with PEP 8 (Style Guide for Python Code)
- Scheduling of heatpump can be set via a ha-entity
- Scheduling of heatpump can be achieved in three ways:
  - on/off
  - heat curve adjustment
  - calculated power
- When setting a state of an entity failed then an error message is written in the log 
  (name of the entity, new failed value)

## [V2024.11.1]
- Fixed an error when getting Tibber-data when using a Tibber pulse: 
only data before today are stored

## [V2024.11.0]
- Fixed a db-error when getting Tibber-data with the default sqlite-db

## [V2024.10.6]
- Fixed a few errors in the graphics for users with more than one battery

## [V2024.10.5]
- Correct error change to winter-time
  
## [V2024.10.4]
- When there are no batteries configured there was a soc-calculation error. This is corrected.
- The color of all the soc-lines are changed to "olive"

## [V2024.10.3]
- There is an extra optionalgraph (for each battery one) which shows the energybalance of the battery(ies).
You can omit this graph with a setting in the "graphics"-section": <br> 
`"battery balance": "False",`
- There was in the dasboard during an optimum calculation sometimes an **internal server error** caused by a too low timeout (30 sec).
The new timeout is raised to 60 sec. 
- When Nordpool data were not present there was a json-error message. This is corrected: there is now a not present message.
- The Nordpool source didn't work anymore. The module with the api library for Nordpool is updated.


## [V2024.10.2]
- New version of entsoe-py module fixed entsoe-issue
- New optional feature is introduced: "reduced hours". With this feature you can limit the max power
(charge and discharge) of your inverter/battery. You can use this to prevent too much noise. (zie DOCS.md)  
- There was a malformed string in an error-message, this is corrected
A new installation with sqlite had a failure, this is corrected.
- There were configuration errors for the sqlite-dialect. These generated errors during reporting.
These are repaired.
- The watchdog restarted the scheduler too often. Now it only restarts the scheduler after a change 
of "options.json" or "secrets.json".

## [V2024.10.1]
- There was an error in reporting with sqlite-db, this is corrected

## Belangrijk
De eerder opgenomen tijden in `options.json` voor het ophalen van meteodata via de scheduler geven regelmatig verkeerde data aan de kant van Meteoserver (in de tijd verschoven). 
Je kunt ze beter vervangen door onderstaande tijden:
```
    "0430": "get_meteo_data",
    "1030": "get_meteo_data",
    "1630": "get_meteo_data",
    "2230": "get_meteo_data",
```
## [V2024.10.0]
- There was an error during saving the calculated soc of more than one battery. This is fixed.
- A better report when there is a json-format error in the settings or secrets file
- The calculated use of a formerly planned engine is beter calculated and taken in account in the 
total consumption and cost
- There was an error in calculating start=time of engine(s), this is corrected.
- The calculated use of a formerly planned engine is now correct reported

## [V2024.8.7]
- The calculated bat-in was not saved; as a consequence the balance report was wrong or not presented 
(error). This corrected.
- Changed pythonmodule postgresql (psycopg2-binary -> psycopg2)

## [V2024.8.6]
- added saving calculated soc's
- added api for presenting calculated soc's
- made get meteo-data redundant, when gfs failed, take harmonie

## [V2024.8.5]
- name changed to Day Ahead Optimizer (from Day Ahead Optimizing)
- DOCS.md expanded with "DAO eerste keer opstarten"
- fixed errors when using the db-engine sqlite
- options_vb.json split in two options:
  - options_example.json, with all examples
  - options_start.json, with the minimum start settings


## [V2024.8.4]
- the extended logging of saving prognoses (prices, meteo-data and calculated consumptions) is moved from info to debug  
- there were issues with "lost connections" in combination with the mysql/mariadb db-engine; 
with extra parameters during the engine-initialisation these issues are solved.


## [V2024.8.3]
- there were resource leaks in the graphical module which caused runtime warnings/errors; the leaks are found and sealed.


## [V2024.8.2]

The following changes are implemented:
- for hybrid inverters: you can now limit the power from dc to bat and vice versa with two (optional) settings
(zie DOCS.md):
  - bat_to_dc max power
  - dc_to_bat max power
- there was an error when pv-dc production was higher than the max power of the inverter, this is corrected.
- the prognoses table is extended with a column with expected hourly pv-dc production
- there was a resource leak (db-connections) which caused runtime errors; the leak is found and sealed.

## [V2024.8.1]

Fixed two issues:
- when saving calculated prognoses the column "uur" couldn't be saved. This give an error.
- the new calculated entities for battery power are now mentioned in options_vb.json

## [V2024.8.0]
This is a major update with a lot of improvements:
 - The addon works now with 3 possible database engines. This is for the HA database but also for the DAO-database.
It is even possible to work with different engines for HA and DAO. <br>
The following engines are possible:
   - mariadb/mysql
   - progresql
   - sqlite3 <br>
 
    To make it easy for the current users: "mysql/mariadb" is the default engine. 
    So there is for them no need to change something in the settings. 
    Further info in DOCS.md<br><br>
   
 - There are 4 extra possible (=optional) entities which you can use to manage and operate your battery(ies):
   - entity from battery: how much energy is going from the battery to the dc-bar (W)
   - entity from pv: how much energy is going from the dc-solar system to the dc-bar (W)
   - entity from ac: how much energy is going from the inverter to the dc-bar (W)
   - entity calculated soc: how what is the expected value of the SoC after this hour (%)<br>

   This expansion is made for customers with hybrid inverters (Deye, Growatt etc.)
so they can better manage there batteries with DAO.<br>
Further info in DOCS.md<br><br>

- DAO stops with the naming of `victron` in the settings. The name of the setting `entity stop victron` is
"deprecated" and will change in the near future to `entity stop inverter`. <br>
For now the old name still works, but you get a warning and a request to change in the logging.


## [V2024.5.6]
- When there is "no battery" configured in the settings the program produced a "list indexout of range".
This error is solved.
- The error messages are now more clear and accurate: correct filename and line nr.
- There was an error in the dasbboard invoking a report (Report\Balans). This error is solved.


## [V2024.5.5]
There is a fourth source added to get day-ahead prices: tibber.
In cases as on June 25th when nordpool and entsoe have don't have epex prices you can get them from Tibber. 

## [V2024.5.4]
- If there are not enough meteo from Meteoserver from the fineley meshed model (Harmonie), 
then the missing data are retrieved from the coarse model (GFS).<br>
Conclusion:the optimization calculation will now always calculate as far as the day-ahead prices are known.
- The meteo log file was name "tibber_...", this is corrected, and now they are named "meteo_..."
- In the dashboard at the menu-option **Home** and the suboption **tabel** now all loggings (not only calc, but also meteo, prices etc.)
are showed. To begin with the most recent one. 
- Meteograph is now showed in the style as defined in the graph-settings
 

## Breaking change
The filenames of the loggings and the images are again (sorry) changed. After installtion of the new version
are the old files not visible anymore in the dashboard. But you can see them with your favorite file-explorer in combination with the Samba add-on. 
## [V2024.5.6]
- When there is "no battery" configured in the settings the program produced a "list indexout of range".
This error is solved.
- The error messages are now more clear and accurate: correct filename and line nr.
- There was an error in the dasbboard invoking a report (Report\Balans). This error is solved.

## [V2024.5.5]
There is a fourth source added to get day-ahead prices: **tibber**.<br>
In cases as on June 25th when Nordpool and Entsoe don't have epex prices you can get them from Tibber. 

## [V2024.5.4]
- If there are not enough meteo from Meteoserver from the fineley meshed model (Harmonie), 
then the missing data are retrieved from the coarse model (GFS).<br>
Conclusion:the optimization calculation will now always calculate as far as the day-ahead prices are known.
- The meteo log file was name "tibber_...", this is corrected, and now they are named "meteo_..."
- In the dashboard at the menu-option **Home** and the suboption **tabel** now all loggings (not only calc, but also meteo, prices etc.)
are showed. To begin with the most recent one. 
- Meteograph is now showed in the style as defined in the graph-settings
 

## Breaking change
The filenames of the loggings and the images are again (sorry) changed. After installtion of the new version
are the old files not visible anymore in the dashboard. But you can see them with your favorite file-explorer in combination with the Samba add-on. 

## [V2024.5.3]
- Fixed the calculation stop when prognose arrays are not equal. Further tests are necessay!!
- The use of the `"entity pv switch"` in solar installations (pv_ac as well as pv_dc) is now optional. 
When entity is not mentioned in the settings in one or more of your pv-installations, that pv-installation(s) will never be turned off. 
- When the program encounters a warning or an error a message is placed in the `notification entity`.
When you have installed the Home Assistant app you can get a notification with that message on your smartphone (zie DOCS.md)
- The filenames of the loggings and the images are again (sorry) changed. After installtion of the new version
are the old files not visible anymore in the dashboard. But you can see them with your favorite file-explorer in combination with the Samba add-on. 


## [V2024.5.2]
- Fixed error retrieving nordpool prices
- There is still a small error in the naming of the logfiles. That will be fixed later.

## [V2024.5.1]
- Hier en daar tekstverduidelijking in DOCS.md
- naamgeving van log- en grafiekbestanden aangepast

## [V2024.5.0]
- Alle output is ondergebracht in het loggingsysteem van Python. Via de instellingen kun je zelf het loglevel instellen
  - debug: veel informatie
  - info (default): wat je nu ook al kreeg
  - warning: waarschuwing bij mogelijke (toekomstige) fouten
  - error: alleen fouten worden gemeld
  Alle output is voorzien van datum/tijd en het bijpassende logging level
- Wanneer door optimalisering PV wordt uitgeschakeld (bij negatieve energieprijzen) wordt in de "niet geoptimlaiseerde grafiek" nu ook
de verwachte PV-productie getoond
- Er zat een foutje in de balans-rapporten van het dashboard. Dit is gerepareerd.
- De code is meer gestroomlijnd. De scheduler is ondergebracht in een aparte module net als de berekeningsmodule.

## [V2024.3.9]
Volgende fouten zijn hersteld:
- er zat een storende fout in `options_vb.json`, zodat een versie installatie niet werkte.
- er zat een fout in een de html-template die een bewerking/berekening initialiseert

## [V2024.3.8]
Een soms optredende fout bij het sommeren van de accutabel zorgde voor het niet doorzetten van de berekende resultaten.
Het sommeren is (tijdelijk) eruit gehaald.

## [V2024.3.7]
- De installatieprocedure is verkort door over te stappen van pip naar uv als tool voor het installeren van Python modules 
- In het laatste uur van het laden van een elektrische auto wordt geen eindtijd doorgegeven aan de entiteit **entity stop charging**
- Format specifier opgenomen voor het invoeren datums bij het ophalen van prijzen.
- DAO is uitgebreid met optionele functionaliteit voor het inplannen van diverse huishuidelijke machines en apparaten (zie DOCS.md)

## [V2024.3.6]
Er is een optionele aanvulling te gebruiken bij het inplannen van het laden van een elektrische auto.
Soms komt het voor het beter is om in een uur maar een deel van dat uur met een beter rendement (en een hoger vermogen)
de auto te laden.
Je kunt nu bij je instellingen een entiteit opgeven (entity stop charging) waarin het programma het eindstip van het 
berekende eindstip opslaat van de oplaadactie in het betreffende (alleen als er niet een heel uur hoeft te worden geladen).
Je zult daar dan zelf in HA een automatisering voor moeten maken die wordt getriggerd op het betreffende tijdstip.
Zie voor informatie en een voorbeeld DOCS.md

## [V2024.3.5]
Bij de uitbreiding van het Run-menu is een storende fout geslopen in het onderdeel waarmee bij nordpool prijzen worden opgehaald.
In deze versie is die fout hersteld.
Alle bestandnamen van all logfiles en grafieken (ook van het ophalen van meteogegevens) zijn nu voorzien van datum-tijd info

## [V2024.3.4]
Er mist een bestand in versie 2024.3.3.
Is hiermee hersteld.

## [V2024.3.3]
Voor de gebruikers die op 3,4 en/of 5 april 2024 geen day ahead prijzen binnen hebben gekregen is in deze versie een kleine
uitbreiding aangebracht in het Run-menu van de webserver. Daarmee kun je nu een vanaf- en tot-datum invullen bij het 
ophalen van de prijsinformatie. Dat werkt bij alle drie de providers (nordpool, entsoe en easyenergy), maar bij nordpool
kun je steeds maar een dag tegelijk ophalen en dat doet hij dan op de ingevulde vanaf-datum.
Meer info in DOCS.md

## [V2024.3.2]
Met de versie 2024.4.0 van Home Asssistant is een nieuw attribuut geintroduceerd (last_reported).  
De nieuwe versie (0.2.1) van module hassapi gaat hier goed mee om, 
de oude versies genereerde foutmeldingen.
Deze versie installeert de nieuwe versie van deze module.

## [V2024.3.1]
In sommige browsers (o.a. Firefox oner Windows) worden oude bestanden van de grafieken getoond.
De naamgeving van de grafieken is aangepast met datum en tijd zodat het probleem over zou moeten zijn.

## [V2024.3.0]
Vanaf deze versie kun je de te gebruiken baseload(s) in de berekening door het systeem zelf laten berekenen.
Zie DOCS.md

## [V2024.2.8]
Er zat een fout in de opgehaalde meteogegevens. In tegenstelling tot de documentatie van 
Meteoserver waren de tijdstippen een uur verschoven. Dit is gecorrigeerd.

## [V2024.2.7]
Er is een extra instelling geintroduceerd voor het inplannen van het opladen van een auto.
De *level margin* (default 0) zorgt desgewenst voor een extra marge voordat opladen wordt ingeplan 
(zie voor meer uitleg DOCS.md)

Heel soms startte een ingeplande berekening een seconde voor het hele uur.
Dat gaf dan veel ongewenste resultaten
Als nu een ingeplande berekening minder dan 10 seconden voor het hele uur start wordt deze 
berekend alsof deze op het hele uur is gestart.

## [V2024.2.6]
De logging van de verwerking van de data voor het laden de van de auto richting HA is nog verder uitgebreid.

## [V2024.2.5]
De logging van de bestaande situatie en de nieuwe situatie voor het laden van de auto
is uitgebreid.

## [V2024.2.4]
De schakelaar is terug voor het aan- en uitzetten van het laden van een elektrische auto

## [V2024.2.3]
Enkele opmaakfoutjes zijn hersteld

## [V2024.2.2]
- De opmaak van de tabel die een overzicht geeft van de invoer van trappen van een e.v. is verbeterd.
- Als "0 ampere" ontbreekt, wordt deze toegevoegd.

## [V2024.2.1]
In deze versie zijn veel zaken toegevoegd en gewijzigd:
- We stappen over op eenzelfde soort **versienummering** als Home Assistant: jaar, maand en opvolgende nummering binnen die maand.
- Voor de rapportages is het niet meer verplicht om de data op te halen bij **Tibber**.
Je kunt dus ook klant zijn bij een andere leverancier (bijv. ANWB). Je haalt dus alle aanroepen voor het ophalen 
van data bij Tibber (`get_tibber_data`) uit de scheduler. In dat geval kan ook het invullen van de url en het token
bij Tibber in de instellingen achterwege blijven. <br>
Om toch goede rapportages te kunnen maken is het dan wel noodzakelijk dat je je verbruiksgegevens van de slimme 
meter bijhoudt in Home Assistant (via de instellingen van het Energiedashboard van HA) en de entiteiten waarmee je deze 
bijhoudt moet je opgeven bij de sectie **report** van de instellingen (zie ook DOCS.md).
- Voor het **opladen van je elektrische auto('s)** kun je nu een lijst met amperages opgeven (eventueel aangevuld met efficiency)
waaruit het programma de voor jouw gunstigste amperages kiest gegeven de prijs van elektriciteit, de capaciteit van je aansluiting
en het tijdstip waarop de auto het jouw gewenste laadniveau moet hebben (zie ook DOCS.md).<br>
**breaking change** Naast de instellingen voor de verschillende laadniveaus moet je nu ook een entiteit ("entity set charging ampere", input_number) opgeven,
waarin het programma de gewenste hoeveelheid ampere kan doorgeven waarmee in het lopende uur geladen moet worden.<br>
- Het invoeren je **baseload** bij je instellingen kan vervallen als het programma jouw baseload kan berekenen uit opgeslagen 
  verbruiken over een voldoende lange periode. <br>
  Daarvoor moet je over minimaal twee maanden de volgende gegevens bijhouden in Home Assistant (via de instellingen van het energiedashboard):
    - de verbruiksgegevens van de slimme meter
    - indien van toepassing het verbruik voor het opladen van je elektrische auto('s)
    - de in- en uitgaande elektriciteit naar en van je thuisbatterij(en)
    - indien van toepassing het verbruik van je wp
    - indien van toepassing het verbruik van je boiler
    - de productie van je zonnepanelen<br>
  
    Bij de instellingen (zie DOCS.md) geef je dan op dat de baseload moet worden berekend en 
  hoeveel dagen terug daarvoor moet worden gerekend. <br>
 **Bonus**: de baseload wordt per weekdag berekend. Met name in het weekend wijkt de baseload af van het 
weekgemiddelde en de verwachting is dat dit de nauwkeurigheid van de voorspellingen ten goede komt.
- Bij een flink aantal instellingen zijn "**default**" (standaard) instellingen geintroduceerd. Dat betekent dat 
je deze instellingen kunt weglaten in het instellingenbestand als de standaard instelling voor jou voldoet.
Belangrijkste instelling die weggelaten kan worden als je het programma als addon op je HomeAssistant-machine
installeert zijn de instellingen voor de communicatiemet Home Assistant. Dit regelt dan de Home Assistant 
supervisor voor je. In DOC.md is een tabel opgenomen van alle instellingen inclusief de default-instelling (voor zover van toepassing)
- De rapportage functie is uitgebreid met een rapportage van je **energiebalans**:
![img_11.png](images/img_11.png)
![img_12.png](images/img_12.png)
Om dat goed te laten werken zul je in Home Assistant (net als voor het berekenen van de baseload) alle verbruiksgegevens
van diverse meters en verbruikers moeten bijhouden(zie voor verdere uitleg DOCS.md)
- Na een berekening is kreeg je al een hele uitdraai van allerlei berekeningen.
Met name de tabel met de in- en uitgaande energie en de efficiency van je thuisbatterij(en) riep hier en daar wat vragen op.
Deze tabel is nu aangepast (de berekeningen zijn hetzelfde):
```   
   In- en uitgaande energie per uur batterij: Accu1
   
   uur   ac->    eff   ->dc pv->dc   dc->    eff  ->bat  o_eff    SoC
          kWh      %    kWh    kWh    kWh      %    kWh      %      %
    15   0.00     --   0.00   0.00   0.00     --   0.00     --  43.50
    16   0.00     --   0.00   0.00   0.00     --   0.00     --  43.50
    17  -1.20  95.50  -1.26   0.00  -1.26  98.00  -1.28  93.59  39.23
    18  -3.60  93.40  -3.85   0.00  -3.85  98.00  -3.93  91.53  26.12
    19  -2.26  94.90  -2.39   0.00  -2.39  98.00  -2.43  93.00  18.00
    20   0.00     --   0.00   0.00   0.00     --   0.00     --  18.00
    21   0.00     --   0.00   0.00   0.00     --   0.00     --  18.00
    22   0.00     --   0.00   0.00   0.00     --   0.00     --  18.00
    23   0.00     --   0.00   0.00   0.00     --   0.00     --  18.00
Totaal  -7.06     --  -7.50   0.00  -7.50     --  -7.65     --       
```
## [Unreleased]
De volgende zaken staan nog op de todo lijst:
- Alle uitvoer omzetten naar logger 
- dashboard afmaken

## [V0.4.73]
In deze versie zijn de volgende zaken gewijzigd:
- fout bij niet melden van datum/tijd van notificatie opgelost
- op een aantal punten is de documentatie verhelderd
- optioneel: <br>
  - het basisverbruik (baseload) kan berekend worden uit de geschiedenis (zie DOCS.md)
  - voor het goed kunnen berekenen van de baseload dient een lijst met sensoren ingevuld te worden 
    het verbruik/productie van inkoop, maar ook van de batterij(en) en 
    de stuurbare verbruikers/producenten registreren.

## [V0.4.72]
- apparmor is geimplementeerd
- er is icon toegevoegd voor de zijbalk 

## [V0.4.70]
- apparmor is (gedeeltelijk) geactiveerd
- het creeeren van de tables en de benodigde inhoud in de database wordt 
na installatie of update van de addon door de software uitgevoerd

## [V0.4.61]
- kleuren DOCS.md staan nu goed
- addon kan ook voor niet-admin gebruikers in zijbalk worden geplaatst
- notificatie datum/tijd moet nu werken
- in titels wordt nu alleen nog maar "Optimization" gebruik

## [V0.4.57] 2024-01-20
### Added
- Ingress is toegevoegd aan de presentatie van de addon via het dashboard ("toon zijbalk")
### Changed
- README.md is gesplitst:
  - een korte inleiding in het programma (heet nog steeds README.md)
  - een uitgebreide handleiding (DOCS.md) die ook benaderd kan worden via "documentatie" vanuit de addon

## [V0.4.56] 2024-01-14
### Changed
Addon is met volledige ondersteuning voor 64 bit Intel/AMD Processor

## [v0.4.5] - 2024-01-09

### Changed

Het programma is ondergebracht in een addon van Home Assistant.<br>
Voor de addon is alle software geplaatst onder de directory "dao". <br>
Alle documentatie is verplaatst naar docs\MANUAL.md

De volgende update query moet in de database "day_ahead" worden doorgevoerd:
````
UPDATE `day_ahead`.`variabel` SET `code`='pv_ac', `name`='Zonne energie AC' WHERE  `id`=15;
````
### Added
De volgende variabelen worden toegevoegd aan het bestand `variabel`:
```
   INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (17, 'pv_dc', 'Zonne energie DC', 'kWh');
```
In options.json kun je nu het maximale vermogen opgeven van je netwerk aansluiting.
Zie DOCS.md

##[v0.4.0] - 2023-10-15

### Removed
De functionaliteit om via de websocket in HA een berekening te starten is verwijderd.
Dat kan nu via een rest-command: `/api/run`


## [v0.3.1] - 2023-09-12

### Added
- je kunt nu de grafische stijl definieren o.a. darkmode. (zie DOCS.md, graphics) 
- je kunt het presenteren van de grafieken na het uitvoeren van een berekening aan/uit zetten. (zie DOCS.md, graphics)
- de volgende aanvullende python modules moeten worden geinstalleerd:
````
  pip3 install gunicorn ephem
````
- het protocol voor de api en de ws richting Home Assistant is instelbaar (zie in DOCS.md, bij het onderdeel "Home Assistant") 
- voor de ondersteuning van een API moeten berekende resultaten worden opgeslagen.
Daarvoor moeten de volgende variabelen worden toegevoegd aan het bestand `variabel`:
````
INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (9, 'bat_in', 'Batterij in', 'kWh');
INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (10, 'bat_out', 'Batterij uit', 'kWh');
INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (11, 'base', 'Basislast', 'kWh');
INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (12, 'boil', 'Boiler', 'kWh');
INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (13, 'wp', 'Warmtepomp', 'kWh');
INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (14, 'ev', 'Elektrische auto', 'kWh');
INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (15, 'pv', 'Zonnenergie', 'kWh');
INSERT INTO `variabel` (`id`, `code`, `name`, `dim`) VALUES (16, 'soc', 'SoC', '%');
````
Enkele rijen in de tabel `variabel` moeten worden geupdated: <br>
````
UPDATE `day_ahead`.`variabel` SET `name`='Verbruik' WHERE  `code`='cons';
UPDATE `day_ahead`.`variabel` SET `name`='Productie' WHERE  `code`='prod';
UPDATE `day_ahead`.`variabel` SET `name`='Tarief' WHERE  `code`='da';
UPDATE `day_ahead`.`variabel` SET `name`='Globale straling' WHERE  `code`='gr';
UPDATE `day_ahead`.`variabel` SET `name`='Temperatuur' WHERE  `code`='temp';
````
En er moet een extra tabel `prognoses` worden aangemaakt:
````
CREATE TABLE `prognoses` (
	`id` BIGINT(20) UNSIGNED NOT NULL AUTO_INCREMENT,
	`variabel` INT(10) UNSIGNED NOT NULL DEFAULT '0',
	`time` BIGINT(20) UNSIGNED NOT NULL DEFAULT '0',
	`value` FLOAT NULL DEFAULT NULL,
	PRIMARY KEY (`id`) USING BTREE,
	UNIQUE INDEX `variabel_time` (`variabel`, `time`) USING BTREE,
	INDEX `variabel` (`variabel`) USING BTREE,
	INDEX `time` (`time`) USING BTREE
)
COLLATE='utf8mb4_unicode_ci'
ENGINE=InnoDB
AUTO_INCREMENT=1;
````
- de webserver/dashboard is uitgebreid met de volgende functionaliteit:
  * je kunt met een api-call gegevens opvragen die je o.a. kunt gebruiken in Home Assistant 
  om sensoren te voorzien van data en attributen en waar je met de apexcharts-card 
  grafieken kunt maken (zie DOCS.md)
  * je kunt met een api call een berekening of bewerking uitvoeren. Deze nieuwe functionaliteit zal de
  websocket interface vervangen.
  * de "reports" zijn uitgebreid met meer perioden en bij de perioden waar ook de prognose van toepassing
  van toepassing is, kun je "prognose" aan/uit zetten (zie DOCS.md)
  * je kunt via de web-gui alle berekeningen en bewerkingen uitvoeren en je krijgt direct 
  de logging van het resultaat te zien (zie DOCS.md) 

### Fixed
- Het laatste uur (meestal uur 23:00) wordt nu bij de grafieken volledig getoond. Dat geldt ook voor de SoC waarde die om 24:00 uur wordt bereikt.
- Grafieken worden niet meer getoond in de schedule-modus zodat het programma daar niet op blijft hangen
- De pv-productie werd niet goed berekend voor panelen die niet op zuid waren georienteerd.
Dit is aangepast.
- Het tarief voor teruglevering zonder belasting wordt nu berekend zonder de saldering van de 
inkoopvergoeding van de leverancier.
- Bij een tussentijdse berekening (dus niet op het hele uur) werd de boiler te snel ingezet.
Dit is hersteld.

### Changed
- het laden van de batterij (van omvormer naar dc) wordt nu berekend met een zogenaamde "special ordered set"(sos). 
Dit heeft twee voordelen: <br>
  - het rekent veel sneller
  - er wordt makkelijker tussen twee "stages" geinterpoleerd. <br>
  Als dit goed bevalt, zal het ook worden geimplementeerd voor het ontladen (van `dc` naar `ac`) en van `dc` naar batterij en vice versa.<br>
- de prijzengrafieken zijn in blokvorm en uitgelijnd met de verbruiksgrafieken


### Issues
Als het programma draait in scheduler-mode wordt een websocket geopend naar HA zodat vanuit HA een 
optimaliseringsberekening kan worden gestart.
Als HA stopt (bijv. voor een update) dan blijft de websocket "in de lucht" maar is niet meer effectief.

### Removed


### Deprecated

- geen

### Security

- geen

## [v0.3.0] - 2023-08-18

### Added

- de staafjes van de staafgrafieken worden links aan het uurtijdstip uitgelijnd
- de grafieklijnen van de prijzen zijn nu stapsgewijs
- via de optie **graphics** kun je kiezen welke prijzen moeten worden getoond in de grafiek met prijzen (zie README)
- als je een berekening laat uitvoeren met de parameter **debug** krijg je nu meer info welke instellingen zouden zijn 
aangepast als je de berekening zonder **debug** zou hebben laten uitvoeren
- de webserver /het dasboard kan gedeeltelijk worden gebruikt (zie README)
- een input_datetime entity die wordt geupdate als door het programma een taak wordt uitgevoerd.
- een logger is toegevoegd aan de webserver (wordt straks dashboard). <br>
De loggings zijn te vinden in data\log\dashboard.log.
- versienummer in bestand _version.py
- check op voldoende aantal rijen bij prognose data (dynamische prijzen en meteo)
    - bij 2 rijen of minder wordt er niet gerekend<br>
    - bij 3 tot 8 rijen wordt er wel gerekend, maar wordt er wel een waarschuwing afgegeven 
    
- een changelog
- naar keuze datum-tijd of alleen tijd input helper voor aangeven wanneer een elektrische auto geladen moet zijn

### Fixed

- Tijdens een lopend uur (dus met een eerste uur wat minder dan 60 minuten duurt)
gaf het programma verkeerde resultaten voor dat eerste uur. Dit is gefixed.
- ws parameter overal omgezet naar self.w_socket
- naar keuze datum-tijd of alleen tijd input helper voor aangeven wanneer een elektrische auto geladen moet zijn

### Changed
    
- laden auto wordt alleen uitgezet als auto thuis is (en aangesloten) 
- ongebruikte instellingen uit DOCS.md gehaald
- navigatieknoppen in webserver bij "home" omgezet
- menuoptie **Meteo** in webserver voorzien van toelichting "in ontwikkeling"
- notificatie via Home Assistant toegevoegd. Zie voor meer informatie DOCS.md bij **notification entity**
- in het instellingenbestand options.json is de naam van de entity aanduiding veranderd: <br>
`"entity ready time"` wordt `"entity ready datetime"`
- aanvullingen en wijzigingen in DOCS.md


### Issues
Als het programma draait in scheduler-mode wordt een websocket geopend naar HA zodat vanuit HA een 
optimaliseringsberekening kan worden gestart.
Als HA stopt (bijv. voor een update) dan blijft de websocket "in de lucht" maar is niet meer effectief.

### Removed

- prog/da_webserver.py verwijderd

### Deprecated

- geen

### Security

- geen
