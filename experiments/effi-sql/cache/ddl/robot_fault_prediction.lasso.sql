CREATE TABLE actuation_data (
  actreg TEXT NOT NULL,
  actoperref TEXT,
  actrecref TEXT,
  tcpxval REAL,
  tcpyval REAL,
  tcpzval REAL,
  tcp_rxval REAL,
  tcp_ryval REAL,
  tcp_rzval REAL,
  tcpspeedval REAL,
  tcpaccelval REAL,
  pathaccmmval REAL,
  poserrmmval REAL,
  orienterrdegval REAL,
  payloadwval REAL,
  payloadival REAL,
  m1currval REAL,
  m2currval REAL,
  m3currval REAL,
  m4currval REAL,
  m5currval REAL,
  m6currval REAL,
  m1voltval REAL,
  m2voltval REAL,
  m3voltval REAL,
  m4voltval REAL,
  m5voltval REAL,
  m6voltval REAL,
  PRIMARY KEY (actreg)
);

CREATE TABLE joint_condition (
  jcondid BIGINT NOT NULL,
  jcondoperref TEXT,
  jcdetref TEXT,
  joint_health JSONB,
  PRIMARY KEY (jcondid)
);

CREATE TABLE joint_performance (
  jperfid BIGINT NOT NULL,
  jperfoperref TEXT,
  jperfdetref TEXT,
  joint_metrics JSONB,
  PRIMARY KEY (jperfid)
);

CREATE TABLE maintenance_and_fault (
  upkeepactuation TEXT NOT NULL,
  upkeepoperation TEXT,
  faultcodeval TEXT,
  issuecategoryval TEXT,
  issuelevelval TEXT,
  faultpredscore REAL,
  faulttypeestimation TEXT,
  rulhours BIGINT,
  upkeepduedays BIGINT,
  upkeepcostest TEXT,
  PRIMARY KEY (upkeepactuation)
);

CREATE TABLE mechanical_status (
  mechactref TEXT,
  mechoperref TEXT NOT NULL,
  mechdetref TEXT,
  component_status JSONB,
  PRIMARY KEY (mechoperref)
);

CREATE TABLE operation (
  operreg TEXT NOT NULL,
  operrecref TEXT,
  totopshrval REAL,
  apptypeval TEXT,
  opermodeval CHAR(25),
  currprogval TEXT,
  progcyclecount BIGINT,
  cycletimesecval REAL,
  axiscountval BIGINT,
  PRIMARY KEY (operreg)
);

CREATE TABLE performance_and_safety (
  effectivenessactuation TEXT NOT NULL,
  effectivenessrobot TEXT,
  conditionindexval REAL,
  effectivenessindexval REAL,
  qualitymeasureval REAL,
  energyusekwhval TEXT,
  pwrfactorval TEXT,
  airpressval REAL,
  safetystateval TEXT,
  zoneviolnum BIGINT,
  emergencystopcount BIGINT,
  collisioncount BIGINT,
  overloadcnt BIGINT,
  speedviolnum BIGINT,
  calibstateval CHAR(20),
  toolchangecount BIGINT,
  toolwearpct TEXT,
  PRIMARY KEY (effectivenessactuation)
);

CREATE TABLE robot_details (
  botdetreg TEXT NOT NULL,
  mfgnameval TEXT,
  modelseriesval TEXT,
  bottypeval CHAR(15),
  payloadcapkg REAL,
  reachmmval BIGINT,
  instdateval DATE,
  fwversionval TEXT,
  ctrltypeval TEXT,
  PRIMARY KEY (botdetreg)
);

CREATE TABLE robot_record (
  recreg TEXT,
  rects TIMESTAMP NOT NULL,
  botcode TEXT NOT NULL,
  PRIMARY KEY (botcode)
);

CREATE TABLE system_controller (
  systemoverseeractuation TEXT NOT NULL,
  systemoverseeroperation TEXT,
  overseerloadvalue REAL,
  memuseval REAL,
  overseerthermallevel TEXT,
  cabtempval REAL,
  cabhumiditylevel TEXT,
  PRIMARY KEY (systemoverseeractuation)
);
