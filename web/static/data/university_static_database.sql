-- Single comprehensive static database for the XData University schema
-- This is the ONE static database used for all university schema demos

-- Departments
INSERT INTO department (dept_name, building, budget) VALUES
  ('Computer Science', 'Turing', 900000),
  ('Mathematics', 'Gauss', 700000),
  ('Physics', 'Newton', 800000),
  ('Biology', 'Darwin', 600000),
  ('Chemistry', 'Mendeleev', 650000);

-- Instructors
INSERT INTO instructor (ID, name, dept_name, salary) VALUES
  ('10101', 'Dr. Turing', 'Computer Science', 85000),
  ('12121', 'Dr. Gauss', 'Mathematics', 82000),
  ('15151', 'Dr. Newton', 'Physics', 78000),
  ('22222', 'Dr. Darwin', 'Biology', 75000),
  ('33333', 'Dr. Curie', 'Chemistry', 80000),
  ('44444', 'Dr. Einstein', 'Physics', 90000),
  ('55555', 'Dr. Hawking', 'Physics', 95000);

-- Courses
INSERT INTO course (course_id, title, dept_name, credits) VALUES
  ('CS-101', 'Intro to Programming', 'Computer Science', 4),
  ('CS-190', 'Game Design', 'Computer Science', 4),
  ('CS-315', 'Robotics', 'Computer Science', 3),
  ('CS-319', 'Image Processing', 'Computer Science', 3),
  ('CS-347', 'Database Systems', 'Computer Science', 3),
  ('EE-181', 'Intro to Digital Systems', 'Computer Science', 3),
  ('MU-199', 'Music Video', 'Mathematics', 3),
  ('PHY-101', 'Physical Principles', 'Physics', 4),
  ('BIO-101', 'Intro to Biology', 'Biology', 4),
  ('BIO-301', 'Genetics', 'Biology', 4),
  ('CHEM-101', 'General Chemistry', 'Chemistry', 4);

-- Classrooms
INSERT INTO classroom (building, room_number, capacity) VALUES
  ('Turing', '101', 30),
  ('Turing', '102', 40),
  ('Turing', '103', 35),
  ('Gauss', '201', 50),
  ('Gauss', '202', 45),
  ('Newton', '301', 40),
  ('Newton', '302', 30),
  ('Darwin', '401', 35),
  ('Darwin', '402', 40),
  ('Mendeleev', '501', 30);

-- Time slots
INSERT INTO time_slot (time_slot_id, day, start_hr, start_min, end_hr, end_min) VALUES
  ('TS1', 'M', 9, 0, 10, 30),
  ('TS2', 'M', 11, 0, 12, 30),
  ('TS3', 'T', 9, 0, 10, 30),
  ('TS4', 'W', 14, 0, 15, 30),
  ('TS5', 'R', 9, 0, 10, 30),
  ('TS6', 'F', 11, 0, 12, 30);

-- Sections
INSERT INTO section (course_id, sec_id, semester, year, building, room_number, time_slot_id) VALUES
  ('CS-101', '1', 'Fall', 2023, 'Turing', '101', 'TS1'),
  ('CS-101', '2', 'Fall', 2023, 'Turing', '102', 'TS2'),
  ('CS-190', '1', 'Fall', 2023, 'Turing', '103', 'TS3'),
  ('CS-315', '1', 'Fall', 2023, 'Turing', '101', 'TS4'),
  ('CS-319', '1', 'Fall', 2023, 'Turing', '102', 'TS5'),
  ('CS-347', '1', 'Fall', 2023, 'Turing', '103', 'TS6'),
  ('MU-199', '1', 'Fall', 2023, 'Gauss', '201', 'TS1'),
  ('PHY-101', '1', 'Fall', 2023, 'Newton', '301', 'TS2'),
  ('BIO-101', '1', 'Fall', 2023, 'Darwin', '401', 'TS3'),
  ('CHEM-101', '1', 'Fall', 2023, 'Mendeleev', '501', 'TS4'),
  ('CS-101', '1', 'Spring', 2024, 'Turing', '101', 'TS1'),
  ('CS-347', '1', 'Spring', 2024, 'Turing', '102', 'TS2'),
  ('PHY-101', '1', 'Spring', 2024, 'Newton', '301', 'TS3'),
  ('BIO-301', '1', 'Spring', 2024, 'Darwin', '401', 'TS4');

-- Teaches
INSERT INTO teaches (ID, course_id, sec_id, semester, year) VALUES
  ('10101', 'CS-101', '1', 'Fall', 2023),
  ('10101', 'CS-101', '2', 'Fall', 2023),
  ('10101', 'CS-190', '1', 'Fall', 2023),
  ('12121', 'MU-199', '1', 'Fall', 2023),
  ('15151', 'PHY-101', '1', 'Fall', 2023),
  ('22222', 'BIO-101', '1', 'Fall', 2023),
  ('33333', 'CHEM-101', '1', 'Fall', 2023),
  ('10101', 'CS-101', '1', 'Spring', 2024),
  ('10101', 'CS-347', '1', 'Spring', 2024),
  ('15151', 'PHY-101', '1', 'Spring', 2024),
  ('22222', 'BIO-301', '1', 'Spring', 2024);

-- Students (with varying tot_cred to test the > 30 filter)
INSERT INTO student (ID, name, dept_name, tot_cred) VALUES
  -- Computer Science students
  ('10001', 'Alice', 'Computer Science', 64),   -- > 30
  ('10002', 'Bob', 'Computer Science', 45),     -- > 30
  ('10003', 'Carol', 'Computer Science', 38),   -- > 30
  ('10004', 'Dave', 'Computer Science', 31),    -- > 30
  ('10005', 'Eve', 'Computer Science', 30),     -- = 30 (boundary)
  ('10006', 'Frank', 'Computer Science', 28),   -- < 30
  ('10007', 'Grace', 'Computer Science', 25),   -- < 30
  ('10008', 'Heidi', 'Computer Science', 20),   -- < 30
  ('10009', 'Ivan', 'Computer Science', 15),    -- < 30
  ('10010', 'Judy', 'Computer Science', 10),    -- < 30
  -- Mathematics students
  ('20001', 'Kevin', 'Mathematics', 55),        -- > 30
  ('20002', 'Laura', 'Mathematics', 42),        -- > 30
  ('20003', 'Mike', 'Mathematics', 35),         -- > 30
  ('20004', 'Nina', 'Mathematics', 28),         -- < 30
  ('20005', 'Oscar', 'Mathematics', 22),        -- < 30
  -- Physics students
  ('30001', 'Peggy', 'Physics', 60),            -- > 30
  ('30002', 'Quinn', 'Physics', 48),            -- > 30
  ('30003', 'Rupert', 'Physics', 33),           -- > 30
  ('30004', 'Sybil', 'Physics', 30),            -- = 30 (boundary)
  ('30005', 'Trent', 'Physics', 25),            -- < 30
  -- Biology students
  ('40001', 'Uma', 'Biology', 40),              -- > 30
  ('40002', 'Victor', 'Biology', 35),           -- > 30
  ('40003', 'Wendy', 'Biology', 20),            -- < 30
  -- Chemistry students
  ('50001', 'Xavier', 'Chemistry', 45),         -- > 30
  ('50002', 'Yvonne', 'Chemistry', 25);         -- < 30

-- Advisor relationships
INSERT INTO advisor (s_ID, i_ID) VALUES
  ('10001', '10101'), ('10002', '10101'), ('10003', '10101'), ('10004', '10101'),
  ('10005', '10101'), ('10006', '10101'), ('10007', '10101'), ('10008', '10101'),
  ('10009', '10101'), ('10010', '10101'),
  ('20001', '12121'), ('20002', '12121'), ('20003', '12121'), ('20004', '12121'), ('20005', '12121'),
  ('30001', '15151'), ('30002', '15151'), ('30003', '15151'), ('30004', '15151'), ('30005', '15151'),
  ('40001', '22222'), ('40002', '22222'), ('40003', '22222'),
  ('50001', '33333'), ('50002', '33333');

-- Takes (student course enrollments with grades)
INSERT INTO takes (ID, course_id, sec_id, semester, year, grade) VALUES
  -- Computer Science students
  ('10001', 'CS-101', '1', 'Fall', 2023, 'A'),
  ('10001', 'CS-347', '1', 'Fall', 2023, 'A-'),
  ('10002', 'CS-101', '1', 'Fall', 2023, 'B+'),
  ('10002', 'CS-315', '1', 'Fall', 2023, 'A'),
  ('10003', 'CS-101', '2', 'Fall', 2023, 'B'),
  ('10003', 'CS-190', '1', 'Fall', 2023, 'A'),
  ('10004', 'CS-101', '1', 'Fall', 2023, 'B-'),
  ('10004', 'CS-319', '1', 'Fall', 2023, 'A-'),
  ('10005', 'CS-101', '2', 'Fall', 2023, 'C+'),
  ('10006', 'CS-101', '1', 'Fall', 2023, 'B'),
  ('10007', 'CS-190', '1', 'Fall', 2023, 'B+'),
  ('10008', 'CS-101', '1', 'Fall', 2023, 'C'),
  ('10009', 'CS-101', '2', 'Fall', 2023, 'B-'),
  ('10010', 'CS-101', '1', 'Fall', 2023, 'C'),
  -- Mathematics students
  ('20001', 'MU-199', '1', 'Fall', 2023, 'A'),
  ('20002', 'MU-199', '1', 'Fall', 2023, 'A-'),
  ('20003', 'MU-199', '1', 'Fall', 2023, 'B+'),
  ('20004', 'MU-199', '1', 'Fall', 2023, 'B'),
  ('20005', 'MU-199', '1', 'Fall', 2023, 'C+'),
  -- Physics students
  ('30001', 'PHY-101', '1', 'Fall', 2023, 'A'),
  ('30002', 'PHY-101', '1', 'Fall', 2023, 'B+'),
  ('30003', 'PHY-101', '1', 'Fall', 2023, 'A-'),
  ('30004', 'PHY-101', '1', 'Fall', 2023, 'B'),
  ('30005', 'PHY-101', '1', 'Fall', 2023, 'C'),
  -- Biology students
  ('40001', 'BIO-101', '1', 'Fall', 2023, 'A'),
  ('40002', 'BIO-101', '1', 'Fall', 2023, 'A-'),
  ('40003', 'BIO-101', '1', 'Fall', 2023, 'B'),
  -- Chemistry students
  ('50001', 'CHEM-101', '1', 'Fall', 2023, 'A'),
  ('50002', 'CHEM-101', '1', 'Fall', 2023, 'B+');

-- Prerequisites
INSERT INTO prereq (course_id, prereq_id) VALUES
  ('CS-190', 'CS-101'),
  ('CS-315', 'CS-101'),
  ('CS-319', 'CS-101'),
  ('CS-347', 'CS-101'),
  ('BIO-301', 'BIO-101');

-- Grade values
INSERT INTO grade_value (grade, value) VALUES
  ('A+', 4.0), ('A', 4.0), ('A-', 3.7),
  ('B+', 3.3), ('B', 3.0), ('B-', 2.7),
  ('C+', 2.3), ('C', 2.0), ('C-', 1.7),
  ('D+', 1.3), ('D', 1.0), ('D-', 0.7),
  ('F', 0.0);