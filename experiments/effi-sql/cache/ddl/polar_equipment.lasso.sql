CREATE TABLE CabinEnvironment (
  CABIN_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  loc_link TEXT,
  comm_link BIGINT,
  cabin_env_snapshot JSONB,
  PRIMARY KEY (CABIN_ID)
);

CREATE TABLE ChassisAndVehicle (
  CHASSIS_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  trans_link BIGINT,
  engine_link BIGINT,
  ground_vehicle_status JSONB,
  PRIMARY KEY (CHASSIS_ID)
);

CREATE TABLE Communication (
  COMM_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  loc_link TEXT,
  GPS_signal TEXT,
  sat_conn_stat TEXT,
  radioSignal_dBm REAL,
  radioFreq_mhz REAL,
  antenna_stat TEXT,
  netLatency_ms REAL,
  dataRate_kbps REAL,
  wifiSignal_dBm REAL,
  btStatus TEXT,
  opmaint_link BIGINT,
  PRIMARY KEY (COMM_ID)
);

CREATE TABLE EngineAndFluids (
  ENGINE_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  batt_link BIGINT,
  opmaint_link BIGINT,
  engine_fluids_snapshot JSONB,
  PRIMARY KEY (ENGINE_ID)
);

CREATE TABLE Equipment (
  EQUIP_CODE TEXT NOT NULL,
  EquipType TEXT NOT NULL,
  model_name TEXT,
  MakerName TEXT,
  SERVICE_YRS BIGINT,
  utilPercent REAL,
  RELIAB_IDX REAL,
  PRIMARY KEY (EQUIP_CODE)
);

CREATE TABLE EquipmentType (
  EquipType TEXT NOT NULL,
  type_indices JSONB,
  PRIMARY KEY (EquipType)
);

CREATE TABLE LightingAndSafety (
  LIGHT_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  lightingStat TEXT,
  lightIntensityPct REAL,
  extLightStat TEXT,
  emerLightStat TEXT,
  fireDetectStat TEXT,
  smokeDetectStat TEXT,
  COdetectStat TEXT,
  gasDetectStat TEXT,
  emerStopStat TEXT,
  alarm_stat TEXT,
  safetySysStat TEXT,
  lifeSupportStat TEXT,
  O2SupplyStat TEXT,
  medEquipStat TEXT,
  wasteMgmtStat TEXT,
  waterSupplyStat TEXT,
  PRIMARY KEY (LIGHT_ID)
);

CREATE TABLE Location (
  STATION_name TEXT NOT NULL,
  TimeStamp TIMESTAMP,
  locType TEXT,
  LAT_deg REAL,
  LON_deg REAL,
  altitude_m REAL,
  PRIMARY KEY (STATION_name)
);

CREATE TABLE OperationMaintenance (
  OP_MAINT_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  OPER_hours REAL,
  maintCycleHrs REAL,
  LAST_maint_date DATE,
  NEXT_due_date DATE,
  OPER_status TEXT,
  MAINT_COST_usd REAL,
  repairCostUsd REAL,
  operating_cost_usd REAL,
  crewCertStatus TEXT,
  inspect_status TEXT,
  COMPLIANCE_state TEXT,
  docu_status TEXT,
  comm_link BIGINT,
  PRIMARY KEY (OP_MAINT_ID)
);

CREATE TABLE PowerBattery (
  PWR_BATT_ID BIGINT NOT NULL,
  equip_ref TEXT NOT NULL,
  battery_telemetry JSONB,
  PRIMARY KEY (PWR_BATT_ID)
);

CREATE TABLE Scientific (
  SCI_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  sciEquipStat TEXT,
  dataLogStat TEXT,
  sensorStat TEXT,
  calibrStat TEXT,
  measureAccPct REAL,
  PRIMARY KEY (SCI_ID)
);

CREATE TABLE StationEquipmentType (
  station_name TEXT NOT NULL,
  equip_type TEXT NOT NULL,
  PRIMARY KEY (station_name, equip_type)
);

CREATE TABLE ThermalSolarWindAndGrid (
  THERMAL_ID BIGINT NOT NULL,
  comm_link BIGINT,
  batt_link BIGINT,
  thermalImgStat TEXT,
  insulationStat TEXT,
  heatLoss_kwh REAL,
  solarPanelStat TEXT,
  solarOutput_w REAL,
  solarEffPct REAL,
  solarTempC REAL,
  windTurbineStat TEXT,
  windOutput_w REAL,
  windRPM BIGINT,
  powerGridStat TEXT,
  powerQualIdx REAL,
  backupPowerStat TEXT,
  fuelCellStat TEXT,
  fuelCellOutput_w REAL,
  fuelCellEffPct REAL,
  H2LevelPct REAL,
  O2LevelPct REAL,
  PRIMARY KEY (THERMAL_ID)
);

CREATE TABLE Transmission (
  TRANS_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  engine_link BIGINT,
  transTempC REAL,
  transPress_kpa REAL,
  TRANS_gear TEXT,
  diffTempC REAL,
  axleTempC REAL,
  opmaint_link BIGINT,
  PRIMARY KEY (TRANS_ID)
);

CREATE TABLE WaterAndWaste (
  WATER_ID BIGINT NOT NULL,
  equipRef TEXT NOT NULL,
  waterLevelPct REAL,
  waterPress_kpa REAL,
  waterTempC TEXT,
  waterFlow_lpm REAL,
  waterQualityIdx BIGINT,
  wasteTankPct REAL,
  PRIMARY KEY (WATER_ID)
);

CREATE TABLE WeatherAndStructure (
  WEATHER_ID BIGINT NOT NULL,
  loc_link TEXT,
  opmaint_link BIGINT,
  extTempC REAL,
  windSpeed_ms REAL,
  windDir_deg REAL,
  baroPress_hpa REAL,
  solarRad_wm2 REAL,
  snowDepth_cm BIGINT,
  iceThick_cm REAL,
  visibility_km REAL,
  precipType TEXT,
  precipRate_mmh REAL,
  snowLoad_kgm2 BIGINT,
  structLoadPct REAL,
  structIntegrityStat TEXT,
  vibrLevel_mms2 REAL,
  noiseLevel_dB REAL,
  PRIMARY KEY (WEATHER_ID)
);
