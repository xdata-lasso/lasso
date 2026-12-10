CREATE TABLE alert (
  snapalrt TEXT NOT NULL,
  alrtstate TEXT,
  alrtcnt TEXT,
  maintprio TEXT,
  replprio TEXT,
  PRIMARY KEY (snapalrt)
);

CREATE TABLE electrical_performance (
  snaplink TEXT NOT NULL,
  elec_perf_snapshot JSONB,
  PRIMARY KEY (snaplink)
);

CREATE TABLE environmental_conditions (
  snapref TEXT NOT NULL,
  env_snapshot JSONB,
  PRIMARY KEY (snapref)
);

CREATE TABLE inspection (
  inspectmode TEXT NOT NULL,
  inspectres TEXT,
  inspectdt DATE,
  maintsched TEXT,
  dqscore REAL,
  PRIMARY KEY (inspectmode)
);

CREATE TABLE mechanical_condition (
  snapmk TEXT NOT NULL,
  mech_health_snapshot JSONB,
  PRIMARY KEY (snapmk)
);

CREATE TABLE operational_metrics (
  snapops TEXT NOT NULL,
  mtbfh REAL,
  mttrh REAL,
  maintcost REAL,
  cleancost REAL,
  replcost REAL,
  revloss TEXT,
  optpot TEXT,
  PRIMARY KEY (snapops)
);

CREATE TABLE panel_models (
  modkey TEXT NOT NULL,
  makertag TEXT,
  pnlkind TEXT,
  rated_w REAL,
  effpct REAL,
  degyrrate REAL,
  tempcoeff REAL,
  nomoptempc TEXT,
  PRIMARY KEY (modkey)
);

CREATE TABLE plant_panel_model (
  sitelink TEXT NOT NULL,
  modlink TEXT NOT NULL,
  PRIMARY KEY (sitelink, modlink)
);

CREATE TABLE plant_record (
  snapkey TEXT NOT NULL,
  sitetie TEXT,
  snapts TIMESTAMP,
  PRIMARY KEY (snapkey)
);

CREATE TABLE plants (
  sitekey TEXT NOT NULL,
  sitelabel TEXT,
  cap_mw REAL,
  goliveon DATE,
  modhook TEXT,
  tiltdeg REAL,
  azmdeg REAL,
  recyclenote TEXT,
  docstate TEXT,
  warrstate TEXT,
  warrclaims BIGINT,
  insurstate TEXT,
  complyflag TEXT,
  envtag TEXT,
  PRIMARY KEY (sitekey)
);
