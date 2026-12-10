CREATE TABLE advisor (
  s_id VARCHAR(5) NOT NULL,
  i_id VARCHAR(5),
  PRIMARY KEY (s_id),
  FOREIGN KEY (i_id) REFERENCES instructor (
    id
  ) ON DELETE SET NULL,
  FOREIGN KEY (s_id) REFERENCES student (
    id
  ) ON DELETE CASCADE
);

CREATE TABLE classroom (
  building VARCHAR(15) NOT NULL,
  room_number VARCHAR(7) NOT NULL,
  capacity DECIMAL(4, 0),
  PRIMARY KEY (building, room_number)
);

CREATE TABLE course (
  course_id VARCHAR(8) NOT NULL,
  title VARCHAR(50),
  dept_name VARCHAR(20),
  credits DECIMAL(2, 0),
  CONSTRAINT course_credits_check CHECK ((
    credits > CAST((
      0
    ) AS DECIMAL)
  )),
  PRIMARY KEY (course_id),
  FOREIGN KEY (dept_name) REFERENCES department (
    dept_name
  ) ON DELETE SET NULL
);

CREATE TABLE department (
  dept_name VARCHAR(20) NOT NULL,
  building VARCHAR(15),
  budget DECIMAL(12, 2),
  CONSTRAINT department_budget_check CHECK ((
    budget > CAST((
      0
    ) AS DECIMAL)
  )),
  PRIMARY KEY (dept_name)
);

CREATE TABLE grade_value (
  grade VARCHAR(2) NOT NULL,
  value DECIMAL(4, 2),
  PRIMARY KEY (grade)
);

CREATE TABLE instructor (
  id VARCHAR(5) NOT NULL,
  name VARCHAR(20) NOT NULL,
  dept_name VARCHAR(20),
  salary DECIMAL(8, 2),
  CONSTRAINT instructor_salary_check CHECK ((
    salary > CAST((
      29000
    ) AS DECIMAL)
  )),
  PRIMARY KEY (id),
  FOREIGN KEY (dept_name) REFERENCES department (
    dept_name
  ) ON DELETE SET NULL
);

CREATE TABLE prereq (
  course_id VARCHAR(8) NOT NULL,
  prereq_id VARCHAR(8) NOT NULL,
  PRIMARY KEY (course_id, prereq_id),
  FOREIGN KEY (course_id) REFERENCES course (
    course_id
  ) ON DELETE CASCADE,
  FOREIGN KEY (prereq_id) REFERENCES course (
    course_id
  )
);

CREATE TABLE section (
  course_id VARCHAR(8) NOT NULL,
  sec_id VARCHAR(8) NOT NULL,
  semester VARCHAR(6) NOT NULL,
  year DECIMAL(4, 0) NOT NULL,
  building VARCHAR(15),
  room_number VARCHAR(7),
  time_slot_id VARCHAR(4),
  CONSTRAINT section_semester_check CHECK ((
    CAST((
      semester
    ) AS TEXT) = ANY(
      CAST((
        ARRAY[
          CAST('Fall' AS VARCHAR),
          CAST('Winter' AS VARCHAR),
          CAST('Spring' AS VARCHAR),
          CAST('Summer' AS VARCHAR)
        ]
      ) AS TEXT[])
    )
  )),
  CONSTRAINT section_year_check CHECK ((
    (
      year > CAST((
        1701
      ) AS DECIMAL)
    )
    AND (
      year < CAST((
        2100
      ) AS DECIMAL)
    )
  )),
  PRIMARY KEY (course_id, sec_id, semester, year),
  FOREIGN KEY (building, room_number) REFERENCES classroom (
    building,
    room_number
  ) ON DELETE SET NULL,
  FOREIGN KEY (course_id) REFERENCES course (
    course_id
  ) ON DELETE CASCADE
);

CREATE TABLE student (
  id VARCHAR(5) NOT NULL,
  name VARCHAR(20) NOT NULL,
  dept_name VARCHAR(20),
  tot_cred DECIMAL(3, 0),
  CONSTRAINT student_tot_cred_check CHECK ((
    tot_cred >= CAST((
      0
    ) AS DECIMAL)
  )),
  PRIMARY KEY (id),
  FOREIGN KEY (dept_name) REFERENCES department (
    dept_name
  ) ON DELETE SET NULL
);

CREATE TABLE takes (
  id VARCHAR(5) NOT NULL,
  course_id VARCHAR(8) NOT NULL,
  sec_id VARCHAR(8) NOT NULL,
  semester VARCHAR(6) NOT NULL,
  year DECIMAL(4, 0) NOT NULL,
  grade VARCHAR(2),
  PRIMARY KEY (id, course_id, sec_id, semester, year),
  FOREIGN KEY (course_id, sec_id, semester, year) REFERENCES section (
    course_id,
    sec_id,
    semester,
    year
  ) ON DELETE CASCADE,
  FOREIGN KEY (id) REFERENCES student (
    id
  ) ON DELETE CASCADE
);

CREATE TABLE teaches (
  id VARCHAR(5) NOT NULL,
  course_id VARCHAR(8) NOT NULL,
  sec_id VARCHAR(8) NOT NULL,
  semester VARCHAR(6) NOT NULL,
  year DECIMAL(4, 0) NOT NULL,
  PRIMARY KEY (id, course_id, sec_id, semester, year),
  FOREIGN KEY (course_id, sec_id, semester, year) REFERENCES section (
    course_id,
    sec_id,
    semester,
    year
  ) ON DELETE CASCADE,
  FOREIGN KEY (id) REFERENCES instructor (
    id
  ) ON DELETE CASCADE
);

CREATE TABLE time_slot (
  time_slot_id VARCHAR(4) NOT NULL,
  day VARCHAR(1) NOT NULL,
  start_hr DECIMAL(2, 0) NOT NULL,
  start_min DECIMAL(2, 0) NOT NULL,
  end_hr DECIMAL(2, 0),
  end_min DECIMAL(2, 0),
  CONSTRAINT time_slot_end_hr_check CHECK ((
    (
      end_hr >= CAST((
        0
      ) AS DECIMAL)
    )
    AND (
      end_hr < CAST((
        24
      ) AS DECIMAL)
    )
  )),
  CONSTRAINT time_slot_end_min_check CHECK ((
    (
      end_min >= CAST((
        0
      ) AS DECIMAL)
    )
    AND (
      end_min < CAST((
        60
      ) AS DECIMAL)
    )
  )),
  CONSTRAINT time_slot_start_hr_check CHECK ((
    (
      start_hr >= CAST((
        0
      ) AS DECIMAL)
    )
    AND (
      start_hr < CAST((
        24
      ) AS DECIMAL)
    )
  )),
  CONSTRAINT time_slot_start_min_check CHECK ((
    (
      start_min >= CAST((
        0
      ) AS DECIMAL)
    )
    AND (
      start_min < CAST((
        60
      ) AS DECIMAL)
    )
  )),
  PRIMARY KEY (time_slot_id, day, start_hr, start_min)
);
