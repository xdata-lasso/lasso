CREATE TABLE actuation_data (
    actreg text NOT NULL,
    actoperref text,
    actrecref text,
    tcpxval real,
    tcpyval real,
    tcpzval real,
    tcp_rxval real,
    tcp_ryval real,
    tcp_rzval real,
    tcpspeedval real,
    tcpaccelval real,
    pathaccmmval real,
    poserrmmval real,
    orienterrdegval real,
    payloadwval real,
    payloadival real,
    m1currval real,
    m2currval real,
    m3currval real,
    m4currval real,
    m5currval real,
    m6currval real,
    m1voltval real,
    m2voltval real,
    m3voltval real,
    m4voltval real,
    m5voltval real,
    m6voltval real
);

CREATE TABLE joint_condition (
    jcondid bigint NOT NULL,
    jcondoperref text,
    jcdetref text,
    joint_health jsonb
);

CREATE SEQUENCE joint_condition_jcondid_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE joint_condition_jcondid_seq OWNED BY joint_condition.jcondid;

CREATE TABLE joint_performance (
    jperfid bigint NOT NULL,
    jperfoperref text,
    jperfdetref text,
    joint_metrics jsonb
);

CREATE SEQUENCE joint_performance_jperfid_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE joint_performance_jperfid_seq OWNED BY joint_performance.jperfid;

CREATE TABLE maintenance_and_fault (
    upkeepactuation text NOT NULL,
    upkeepoperation text,
    faultcodeval text,
    issuecategoryval text,
    issuelevelval text,
    faultpredscore real,
    faulttypeestimation text,
    rulhours bigint,
    upkeepduedays bigint,
    upkeepcostest text
);

CREATE TABLE mechanical_status (
    mechactref text,
    mechoperref text NOT NULL,
    mechdetref text,
    component_status jsonb
);

CREATE TABLE operation (
    operreg text NOT NULL,
    operrecref text,
    totopshrval real,
    apptypeval text,
    opermodeval character(25),
    currprogval text,
    progcyclecount bigint,
    cycletimesecval real,
    axiscountval bigint
);

CREATE TABLE performance_and_safety (
    effectivenessactuation text NOT NULL,
    effectivenessrobot text,
    conditionindexval real,
    effectivenessindexval real,
    qualitymeasureval real,
    energyusekwhval text,
    pwrfactorval text,
    airpressval real,
    safetystateval text,
    zoneviolnum bigint,
    emergencystopcount bigint,
    collisioncount bigint,
    overloadcnt bigint,
    speedviolnum bigint,
    calibstateval character(20),
    toolchangecount bigint,
    toolwearpct text
);

CREATE TABLE robot_details (
    botdetreg text NOT NULL,
    mfgnameval text,
    modelseriesval text,
    bottypeval character(15),
    payloadcapkg real,
    reachmmval bigint,
    instdateval date,
    fwversionval text,
    ctrltypeval text
);

CREATE TABLE robot_record (
    recreg text,
    rects timestamp without time zone NOT NULL,
    botcode text NOT NULL
);

CREATE TABLE system_controller (
    systemoverseeractuation text NOT NULL,
    systemoverseeroperation text,
    overseerloadvalue real,
    memuseval real,
    overseerthermallevel text,
    cabtempval real,
    cabhumiditylevel text
);

ALTER TABLE ONLY joint_condition ALTER COLUMN jcondid SET DEFAULT nextval('joint_condition_jcondid_seq'::regclass);

ALTER TABLE ONLY joint_performance ALTER COLUMN jperfid SET DEFAULT nextval('joint_performance_jperfid_seq'::regclass);

ALTER TABLE ONLY actuation_data
    ADD CONSTRAINT actuation_data_pkey PRIMARY KEY (actreg);

ALTER TABLE ONLY joint_condition
    ADD CONSTRAINT joint_condition_pkey PRIMARY KEY (jcondid);

ALTER TABLE ONLY joint_performance
    ADD CONSTRAINT joint_performance_pkey PRIMARY KEY (jperfid);

ALTER TABLE ONLY maintenance_and_fault
    ADD CONSTRAINT maintenance_and_fault_pkey PRIMARY KEY (upkeepactuation);

ALTER TABLE ONLY mechanical_status
    ADD CONSTRAINT mechanical_status_pkey PRIMARY KEY (mechoperref);

ALTER TABLE ONLY operation
    ADD CONSTRAINT operation_pkey PRIMARY KEY (operreg);

ALTER TABLE ONLY performance_and_safety
    ADD CONSTRAINT performance_and_safety_pkey PRIMARY KEY (effectivenessactuation);

ALTER TABLE ONLY robot_details
    ADD CONSTRAINT robot_details_pkey PRIMARY KEY (botdetreg);

ALTER TABLE ONLY robot_record
    ADD CONSTRAINT robot_record_pkey PRIMARY KEY (botcode);

ALTER TABLE ONLY system_controller
    ADD CONSTRAINT system_controller_pkey PRIMARY KEY (systemoverseeractuation);

ALTER TABLE ONLY actuation_data
    ADD CONSTRAINT actuation_data_actoperref_fkey FOREIGN KEY (actoperref) REFERENCES operation(operreg);

ALTER TABLE ONLY actuation_data
    ADD CONSTRAINT actuation_data_actrecref_fkey FOREIGN KEY (actrecref) REFERENCES robot_record(botcode);

ALTER TABLE ONLY joint_condition
    ADD CONSTRAINT joint_condition_jcdetref_fkey FOREIGN KEY (jcdetref) REFERENCES robot_details(botdetreg);

ALTER TABLE ONLY joint_condition
    ADD CONSTRAINT joint_condition_jcondoperref_fkey FOREIGN KEY (jcondoperref) REFERENCES operation(operreg);

ALTER TABLE ONLY joint_performance
    ADD CONSTRAINT joint_performance_jperfdetref_fkey FOREIGN KEY (jperfdetref) REFERENCES robot_details(botdetreg);

ALTER TABLE ONLY joint_performance
    ADD CONSTRAINT joint_performance_jperfoperref_fkey FOREIGN KEY (jperfoperref) REFERENCES operation(operreg);

ALTER TABLE ONLY maintenance_and_fault
    ADD CONSTRAINT maintenance_and_fault_upkeepactuation_fkey FOREIGN KEY (upkeepactuation) REFERENCES actuation_data(actreg);

ALTER TABLE ONLY maintenance_and_fault
    ADD CONSTRAINT maintenance_and_fault_upkeepoperation_fkey FOREIGN KEY (upkeepoperation) REFERENCES operation(operreg);

ALTER TABLE ONLY mechanical_status
    ADD CONSTRAINT mechanical_status_mechactref_fkey FOREIGN KEY (mechactref) REFERENCES actuation_data(actreg);

ALTER TABLE ONLY mechanical_status
    ADD CONSTRAINT mechanical_status_mechdetref_fkey FOREIGN KEY (mechdetref) REFERENCES robot_details(botdetreg);

ALTER TABLE ONLY mechanical_status
    ADD CONSTRAINT mechanical_status_mechoperref_fkey FOREIGN KEY (mechoperref) REFERENCES operation(operreg);

ALTER TABLE ONLY operation
    ADD CONSTRAINT operation_operrecref_fkey FOREIGN KEY (operrecref) REFERENCES robot_record(botcode);

ALTER TABLE ONLY performance_and_safety
    ADD CONSTRAINT performance_and_safety_effectivenessactuation_fkey FOREIGN KEY (effectivenessactuation) REFERENCES actuation_data(actreg);

ALTER TABLE ONLY performance_and_safety
    ADD CONSTRAINT performance_and_safety_effectivenessrobot_fkey FOREIGN KEY (effectivenessrobot) REFERENCES robot_details(botdetreg);

ALTER TABLE ONLY robot_details
    ADD CONSTRAINT robot_details_botdetreg_fkey FOREIGN KEY (botdetreg) REFERENCES robot_record(botcode);

ALTER TABLE ONLY system_controller
    ADD CONSTRAINT system_controller_systemoverseeractuation_fkey FOREIGN KEY (systemoverseeractuation) REFERENCES actuation_data(actreg);

ALTER TABLE ONLY system_controller
    ADD CONSTRAINT system_controller_systemoverseeroperation_fkey FOREIGN KEY (systemoverseeroperation) REFERENCES operation(operreg);
