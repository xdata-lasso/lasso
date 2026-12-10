CREATE TABLE "CabinEnvironment" (
    "CABIN_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    loc_link text,
    comm_link bigint,
    cabin_env_snapshot jsonb
);

CREATE SEQUENCE "CabinEnvironment_CABIN_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "CabinEnvironment_CABIN_ID_seq" OWNED BY "CabinEnvironment"."CABIN_ID";

CREATE TABLE "ChassisAndVehicle" (
    "CHASSIS_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    trans_link bigint,
    engine_link bigint,
    ground_vehicle_status jsonb
);

CREATE SEQUENCE "ChassisAndVehicle_CHASSIS_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "ChassisAndVehicle_CHASSIS_ID_seq" OWNED BY "ChassisAndVehicle"."CHASSIS_ID";

CREATE TABLE "Communication" (
    "COMM_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    loc_link text,
    "GPS_signal" text,
    sat_conn_stat text,
    "radioSignal_dBm" real,
    "radioFreq_mhz" real,
    antenna_stat text,
    "netLatency_ms" real,
    "dataRate_kbps" real,
    "wifiSignal_dBm" real,
    "btStatus" text,
    opmaint_link bigint
);

CREATE SEQUENCE "Communication_COMM_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "Communication_COMM_ID_seq" OWNED BY "Communication"."COMM_ID";

CREATE TABLE "EngineAndFluids" (
    "ENGINE_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    batt_link bigint,
    opmaint_link bigint,
    engine_fluids_snapshot jsonb
);

CREATE SEQUENCE "EngineAndFluids_ENGINE_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "EngineAndFluids_ENGINE_ID_seq" OWNED BY "EngineAndFluids"."ENGINE_ID";

CREATE TABLE "Equipment" (
    "EQUIP_CODE" text NOT NULL,
    "EquipType" text NOT NULL,
    model_name text,
    "MakerName" text,
    "SERVICE_YRS" bigint,
    "utilPercent" real,
    "RELIAB_IDX" real
);

CREATE TABLE "EquipmentType" (
    "EquipType" text NOT NULL,
    type_indices jsonb
);

CREATE TABLE "LightingAndSafety" (
    "LIGHT_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    "lightingStat" text,
    "lightIntensityPct" real,
    "extLightStat" text,
    "emerLightStat" text,
    "fireDetectStat" text,
    "smokeDetectStat" text,
    "COdetectStat" text,
    "gasDetectStat" text,
    "emerStopStat" text,
    alarm_stat text,
    "safetySysStat" text,
    "lifeSupportStat" text,
    "O2SupplyStat" text,
    "medEquipStat" text,
    "wasteMgmtStat" text,
    "waterSupplyStat" text
);

CREATE SEQUENCE "LightingAndSafety_LIGHT_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "LightingAndSafety_LIGHT_ID_seq" OWNED BY "LightingAndSafety"."LIGHT_ID";

CREATE TABLE "Location" (
    "STATION_name" text NOT NULL,
    "TimeStamp" timestamp without time zone,
    "locType" text,
    "LAT_deg" real,
    "LON_deg" real,
    altitude_m real
);

CREATE TABLE "OperationMaintenance" (
    "OP_MAINT_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    "OPER_hours" real,
    "maintCycleHrs" real,
    "LAST_maint_date" date,
    "NEXT_due_date" date,
    "OPER_status" text,
    "MAINT_COST_usd" real,
    "repairCostUsd" real,
    operating_cost_usd real,
    "crewCertStatus" text,
    inspect_status text,
    "COMPLIANCE_state" text,
    docu_status text,
    comm_link bigint
);

CREATE SEQUENCE "OperationMaintenance_OP_MAINT_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "OperationMaintenance_OP_MAINT_ID_seq" OWNED BY "OperationMaintenance"."OP_MAINT_ID";

CREATE TABLE "PowerBattery" (
    "PWR_BATT_ID" bigint NOT NULL,
    equip_ref text NOT NULL,
    battery_telemetry jsonb
);

CREATE SEQUENCE "PowerBattery_PWR_BATT_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "PowerBattery_PWR_BATT_ID_seq" OWNED BY "PowerBattery"."PWR_BATT_ID";

CREATE TABLE "Scientific" (
    "SCI_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    "sciEquipStat" text,
    "dataLogStat" text,
    "sensorStat" text,
    "calibrStat" text,
    "measureAccPct" real
);

CREATE SEQUENCE "Scientific_SCI_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "Scientific_SCI_ID_seq" OWNED BY "Scientific"."SCI_ID";

CREATE TABLE "StationEquipmentType" (
    station_name text NOT NULL,
    equip_type text NOT NULL
);

CREATE TABLE "ThermalSolarWindAndGrid" (
    "THERMAL_ID" bigint NOT NULL,
    comm_link bigint,
    batt_link bigint,
    "thermalImgStat" text,
    "insulationStat" text,
    "heatLoss_kwh" real,
    "solarPanelStat" text,
    "solarOutput_w" real,
    "solarEffPct" real,
    "solarTempC" real,
    "windTurbineStat" text,
    "windOutput_w" real,
    "windRPM" bigint,
    "powerGridStat" text,
    "powerQualIdx" real,
    "backupPowerStat" text,
    "fuelCellStat" text,
    "fuelCellOutput_w" real,
    "fuelCellEffPct" real,
    "H2LevelPct" real,
    "O2LevelPct" real
);

CREATE SEQUENCE "ThermalSolarWindAndGrid_THERMAL_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "ThermalSolarWindAndGrid_THERMAL_ID_seq" OWNED BY "ThermalSolarWindAndGrid"."THERMAL_ID";

CREATE TABLE "Transmission" (
    "TRANS_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    engine_link bigint,
    "transTempC" real,
    "transPress_kpa" real,
    "TRANS_gear" text,
    "diffTempC" real,
    "axleTempC" real,
    opmaint_link bigint
);

CREATE SEQUENCE "Transmission_TRANS_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "Transmission_TRANS_ID_seq" OWNED BY "Transmission"."TRANS_ID";

CREATE TABLE "WaterAndWaste" (
    "WATER_ID" bigint NOT NULL,
    "equipRef" text NOT NULL,
    "waterLevelPct" real,
    "waterPress_kpa" real,
    "waterTempC" text,
    "waterFlow_lpm" real,
    "waterQualityIdx" bigint,
    "wasteTankPct" real
);

CREATE SEQUENCE "WaterAndWaste_WATER_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "WaterAndWaste_WATER_ID_seq" OWNED BY "WaterAndWaste"."WATER_ID";

CREATE TABLE "WeatherAndStructure" (
    "WEATHER_ID" bigint NOT NULL,
    loc_link text,
    opmaint_link bigint,
    "extTempC" real,
    "windSpeed_ms" real,
    "windDir_deg" real,
    "baroPress_hpa" real,
    "solarRad_wm2" real,
    "snowDepth_cm" bigint,
    "iceThick_cm" real,
    visibility_km real,
    "precipType" text,
    "precipRate_mmh" real,
    "snowLoad_kgm2" bigint,
    "structLoadPct" real,
    "structIntegrityStat" text,
    "vibrLevel_mms2" real,
    "noiseLevel_dB" real
);

CREATE SEQUENCE "WeatherAndStructure_WEATHER_ID_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE "WeatherAndStructure_WEATHER_ID_seq" OWNED BY "WeatherAndStructure"."WEATHER_ID";

ALTER TABLE ONLY "CabinEnvironment" ALTER COLUMN "CABIN_ID" SET DEFAULT nextval('"CabinEnvironment_CABIN_ID_seq"'::regclass);

ALTER TABLE ONLY "ChassisAndVehicle" ALTER COLUMN "CHASSIS_ID" SET DEFAULT nextval('"ChassisAndVehicle_CHASSIS_ID_seq"'::regclass);

ALTER TABLE ONLY "Communication" ALTER COLUMN "COMM_ID" SET DEFAULT nextval('"Communication_COMM_ID_seq"'::regclass);

ALTER TABLE ONLY "EngineAndFluids" ALTER COLUMN "ENGINE_ID" SET DEFAULT nextval('"EngineAndFluids_ENGINE_ID_seq"'::regclass);

ALTER TABLE ONLY "LightingAndSafety" ALTER COLUMN "LIGHT_ID" SET DEFAULT nextval('"LightingAndSafety_LIGHT_ID_seq"'::regclass);

ALTER TABLE ONLY "OperationMaintenance" ALTER COLUMN "OP_MAINT_ID" SET DEFAULT nextval('"OperationMaintenance_OP_MAINT_ID_seq"'::regclass);

ALTER TABLE ONLY "PowerBattery" ALTER COLUMN "PWR_BATT_ID" SET DEFAULT nextval('"PowerBattery_PWR_BATT_ID_seq"'::regclass);

ALTER TABLE ONLY "Scientific" ALTER COLUMN "SCI_ID" SET DEFAULT nextval('"Scientific_SCI_ID_seq"'::regclass);

ALTER TABLE ONLY "ThermalSolarWindAndGrid" ALTER COLUMN "THERMAL_ID" SET DEFAULT nextval('"ThermalSolarWindAndGrid_THERMAL_ID_seq"'::regclass);

ALTER TABLE ONLY "Transmission" ALTER COLUMN "TRANS_ID" SET DEFAULT nextval('"Transmission_TRANS_ID_seq"'::regclass);

ALTER TABLE ONLY "WaterAndWaste" ALTER COLUMN "WATER_ID" SET DEFAULT nextval('"WaterAndWaste_WATER_ID_seq"'::regclass);

ALTER TABLE ONLY "WeatherAndStructure" ALTER COLUMN "WEATHER_ID" SET DEFAULT nextval('"WeatherAndStructure_WEATHER_ID_seq"'::regclass);

ALTER TABLE ONLY "CabinEnvironment"
    ADD CONSTRAINT "CabinEnvironment_pkey" PRIMARY KEY ("CABIN_ID");

ALTER TABLE ONLY "ChassisAndVehicle"
    ADD CONSTRAINT "ChassisAndVehicle_pkey" PRIMARY KEY ("CHASSIS_ID");

ALTER TABLE ONLY "Communication"
    ADD CONSTRAINT "Communication_pkey" PRIMARY KEY ("COMM_ID");

ALTER TABLE ONLY "EngineAndFluids"
    ADD CONSTRAINT "EngineAndFluids_pkey" PRIMARY KEY ("ENGINE_ID");

ALTER TABLE ONLY "EquipmentType"
    ADD CONSTRAINT "EquipmentType_pkey" PRIMARY KEY ("EquipType");

ALTER TABLE ONLY "Equipment"
    ADD CONSTRAINT "Equipment_pkey" PRIMARY KEY ("EQUIP_CODE");

ALTER TABLE ONLY "LightingAndSafety"
    ADD CONSTRAINT "LightingAndSafety_pkey" PRIMARY KEY ("LIGHT_ID");

ALTER TABLE ONLY "Location"
    ADD CONSTRAINT "Location_pkey" PRIMARY KEY ("STATION_name");

ALTER TABLE ONLY "OperationMaintenance"
    ADD CONSTRAINT "OperationMaintenance_pkey" PRIMARY KEY ("OP_MAINT_ID");

ALTER TABLE ONLY "PowerBattery"
    ADD CONSTRAINT "PowerBattery_pkey" PRIMARY KEY ("PWR_BATT_ID");

ALTER TABLE ONLY "Scientific"
    ADD CONSTRAINT "Scientific_pkey" PRIMARY KEY ("SCI_ID");

ALTER TABLE ONLY "StationEquipmentType"
    ADD CONSTRAINT "StationEquipmentType_pkey" PRIMARY KEY (station_name, equip_type);

ALTER TABLE ONLY "ThermalSolarWindAndGrid"
    ADD CONSTRAINT "ThermalSolarWindAndGrid_pkey" PRIMARY KEY ("THERMAL_ID");

ALTER TABLE ONLY "Transmission"
    ADD CONSTRAINT "Transmission_pkey" PRIMARY KEY ("TRANS_ID");

ALTER TABLE ONLY "WaterAndWaste"
    ADD CONSTRAINT "WaterAndWaste_pkey" PRIMARY KEY ("WATER_ID");

ALTER TABLE ONLY "WeatherAndStructure"
    ADD CONSTRAINT "WeatherAndStructure_pkey" PRIMARY KEY ("WEATHER_ID");

ALTER TABLE ONLY "CabinEnvironment"
    ADD CONSTRAINT "CabinEnvironment_comm_link_fkey" FOREIGN KEY (comm_link) REFERENCES "Communication"("COMM_ID");

ALTER TABLE ONLY "CabinEnvironment"
    ADD CONSTRAINT "CabinEnvironment_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "CabinEnvironment"
    ADD CONSTRAINT "CabinEnvironment_loc_link_fkey" FOREIGN KEY (loc_link) REFERENCES "Location"("STATION_name");

ALTER TABLE ONLY "ChassisAndVehicle"
    ADD CONSTRAINT "ChassisAndVehicle_engine_link_fkey" FOREIGN KEY (engine_link) REFERENCES "EngineAndFluids"("ENGINE_ID");

ALTER TABLE ONLY "ChassisAndVehicle"
    ADD CONSTRAINT "ChassisAndVehicle_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "ChassisAndVehicle"
    ADD CONSTRAINT "ChassisAndVehicle_trans_link_fkey" FOREIGN KEY (trans_link) REFERENCES "Transmission"("TRANS_ID");

ALTER TABLE ONLY "Communication"
    ADD CONSTRAINT "Communication_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "Communication"
    ADD CONSTRAINT "Communication_loc_link_fkey" FOREIGN KEY (loc_link) REFERENCES "Location"("STATION_name");

ALTER TABLE ONLY "Communication"
    ADD CONSTRAINT "Communication_opmaint_link_fkey" FOREIGN KEY (opmaint_link) REFERENCES "OperationMaintenance"("OP_MAINT_ID");

ALTER TABLE ONLY "EngineAndFluids"
    ADD CONSTRAINT "EngineAndFluids_batt_link_fkey" FOREIGN KEY (batt_link) REFERENCES "PowerBattery"("PWR_BATT_ID");

ALTER TABLE ONLY "EngineAndFluids"
    ADD CONSTRAINT "EngineAndFluids_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "EngineAndFluids"
    ADD CONSTRAINT "EngineAndFluids_opmaint_link_fkey" FOREIGN KEY (opmaint_link) REFERENCES "OperationMaintenance"("OP_MAINT_ID");

ALTER TABLE ONLY "Equipment"
    ADD CONSTRAINT "Equipment_EquipType_fkey" FOREIGN KEY ("EquipType") REFERENCES "EquipmentType"("EquipType");

ALTER TABLE ONLY "LightingAndSafety"
    ADD CONSTRAINT "LightingAndSafety_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "OperationMaintenance"
    ADD CONSTRAINT "OperationMaintenance_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "PowerBattery"
    ADD CONSTRAINT "PowerBattery_equip_ref_fkey" FOREIGN KEY (equip_ref) REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "Scientific"
    ADD CONSTRAINT "Scientific_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "StationEquipmentType"
    ADD CONSTRAINT "StationEquipmentType_equip_type_fkey" FOREIGN KEY (equip_type) REFERENCES "EquipmentType"("EquipType");

ALTER TABLE ONLY "StationEquipmentType"
    ADD CONSTRAINT "StationEquipmentType_station_name_fkey" FOREIGN KEY (station_name) REFERENCES "Location"("STATION_name");

ALTER TABLE ONLY "ThermalSolarWindAndGrid"
    ADD CONSTRAINT "ThermalSolarWindAndGrid_batt_link_fkey" FOREIGN KEY (batt_link) REFERENCES "PowerBattery"("PWR_BATT_ID");

ALTER TABLE ONLY "ThermalSolarWindAndGrid"
    ADD CONSTRAINT "ThermalSolarWindAndGrid_comm_link_fkey" FOREIGN KEY (comm_link) REFERENCES "Communication"("COMM_ID");

ALTER TABLE ONLY "Transmission"
    ADD CONSTRAINT "Transmission_engine_link_fkey" FOREIGN KEY (engine_link) REFERENCES "EngineAndFluids"("ENGINE_ID");

ALTER TABLE ONLY "Transmission"
    ADD CONSTRAINT "Transmission_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "Transmission"
    ADD CONSTRAINT "Transmission_opmaint_link_fkey" FOREIGN KEY (opmaint_link) REFERENCES "OperationMaintenance"("OP_MAINT_ID");

ALTER TABLE ONLY "WaterAndWaste"
    ADD CONSTRAINT "WaterAndWaste_equipRef_fkey" FOREIGN KEY ("equipRef") REFERENCES "Equipment"("EQUIP_CODE");

ALTER TABLE ONLY "WeatherAndStructure"
    ADD CONSTRAINT "WeatherAndStructure_loc_link_fkey" FOREIGN KEY (loc_link) REFERENCES "Location"("STATION_name");

ALTER TABLE ONLY "WeatherAndStructure"
    ADD CONSTRAINT "WeatherAndStructure_opmaint_link_fkey" FOREIGN KEY (opmaint_link) REFERENCES "OperationMaintenance"("OP_MAINT_ID");
