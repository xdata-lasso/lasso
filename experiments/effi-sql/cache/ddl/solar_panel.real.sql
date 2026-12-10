CREATE TABLE alert (
    snapalrt text NOT NULL,
    alrtstate text,
    alrtcnt text,
    maintprio text,
    replprio text
);

CREATE TABLE electrical_performance (
    snaplink text NOT NULL,
    elec_perf_snapshot jsonb
);

CREATE TABLE environmental_conditions (
    snapref text NOT NULL,
    env_snapshot jsonb
);

CREATE TABLE inspection (
    inspectmode text NOT NULL,
    inspectres text,
    inspectdt date,
    maintsched text,
    dqscore real
);

CREATE TABLE mechanical_condition (
    snapmk text NOT NULL,
    mech_health_snapshot jsonb
);

CREATE TABLE operational_metrics (
    snapops text NOT NULL,
    mtbfh real,
    mttrh real,
    maintcost real,
    cleancost real,
    replcost real,
    revloss text,
    optpot text
);

CREATE TABLE panel_models (
    modkey text NOT NULL,
    makertag text,
    pnlkind text,
    rated_w real,
    effpct real,
    degyrrate real,
    tempcoeff real,
    nomoptempc text
);

CREATE TABLE plant_panel_model (
    sitelink text NOT NULL,
    modlink text NOT NULL
);

CREATE TABLE plant_record (
    snapkey text NOT NULL,
    sitetie text,
    snapts timestamp without time zone
);

CREATE TABLE plants (
    sitekey text NOT NULL,
    sitelabel text,
    cap_mw real,
    goliveon date,
    modhook text,
    tiltdeg real,
    azmdeg real,
    recyclenote text,
    docstate text,
    warrstate text,
    warrclaims bigint,
    insurstate text,
    complyflag text,
    envtag text
);

ALTER TABLE ONLY alert
    ADD CONSTRAINT alert_pkey PRIMARY KEY (snapalrt);

ALTER TABLE ONLY electrical_performance
    ADD CONSTRAINT electrical_performance_pkey PRIMARY KEY (snaplink);

ALTER TABLE ONLY environmental_conditions
    ADD CONSTRAINT environmental_conditions_pkey PRIMARY KEY (snapref);

ALTER TABLE ONLY inspection
    ADD CONSTRAINT inspection_pkey PRIMARY KEY (inspectmode);

ALTER TABLE ONLY mechanical_condition
    ADD CONSTRAINT mechanical_condition_pkey PRIMARY KEY (snapmk);

ALTER TABLE ONLY operational_metrics
    ADD CONSTRAINT operational_metrics_pkey PRIMARY KEY (snapops);

ALTER TABLE ONLY panel_models
    ADD CONSTRAINT panel_models_pkey PRIMARY KEY (modkey);

ALTER TABLE ONLY plant_panel_model
    ADD CONSTRAINT plant_panel_model_pkey PRIMARY KEY (sitelink, modlink);

ALTER TABLE ONLY plant_record
    ADD CONSTRAINT plant_record_pkey PRIMARY KEY (snapkey);

ALTER TABLE ONLY plants
    ADD CONSTRAINT plants_pkey PRIMARY KEY (sitekey);

ALTER TABLE ONLY alert
    ADD CONSTRAINT alert_snapalrt_fkey FOREIGN KEY (snapalrt) REFERENCES plant_record(snapkey);

ALTER TABLE ONLY electrical_performance
    ADD CONSTRAINT electrical_performance_snaplink_fkey FOREIGN KEY (snaplink) REFERENCES plant_record(snapkey);

ALTER TABLE ONLY environmental_conditions
    ADD CONSTRAINT environmental_conditions_snapref_fkey FOREIGN KEY (snapref) REFERENCES plant_record(snapkey);

ALTER TABLE ONLY mechanical_condition
    ADD CONSTRAINT mechanical_condition_snapmk_fkey FOREIGN KEY (snapmk) REFERENCES plant_record(snapkey);

ALTER TABLE ONLY operational_metrics
    ADD CONSTRAINT operational_metrics_snapops_fkey FOREIGN KEY (snapops) REFERENCES plant_record(snapkey);

ALTER TABLE ONLY plant_panel_model
    ADD CONSTRAINT plant_panel_model_modlink_fkey FOREIGN KEY (modlink) REFERENCES panel_models(modkey);

ALTER TABLE ONLY plant_panel_model
    ADD CONSTRAINT plant_panel_model_sitelink_fkey FOREIGN KEY (sitelink) REFERENCES plants(sitekey);

ALTER TABLE ONLY plant_record
    ADD CONSTRAINT plant_record_sitetie_fkey FOREIGN KEY (sitetie) REFERENCES plants(sitekey);

ALTER TABLE ONLY plants
    ADD CONSTRAINT plants_modhook_fkey FOREIGN KEY (modhook) REFERENCES panel_models(modkey);
