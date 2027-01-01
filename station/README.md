# AMR Station (ขั้นแรก: ตั้งค่าเครือข่ายหุ่น)

## บน Pi (ครั้งเดียว)

คัดลอกโฟลเดอร์ `station` ไปที่ Pi แล้วรัน (รหัสเป็นตัวอักษรหรือตัวเลข 8 ตัวขึ้นไป)

    sudo bash install_agent.sh

## บนคอม

ครั้งแรก: `python -m pip install -r station/requirements.txt`

จากนั้นดับเบิลคลิก `start.bat` แล้วใส่ `poom.local` หรือ IP ของ Pi กับรหัสจับคู่ ในหน้า 01 CONNECTION (ตอนยังไม่ได้เชื่อมต่อจะมีหน้านี้หน้าเดียว ตัดการเชื่อมต่อได้ที่หน้า MONITOR) หลังเชื่อมต่อแล้วใช้แถบด้านบนสลับหน้า: MONITOR (กล้อง, LiDAR, โหมดตามคน), MAPPING, NAVIGATION (ดูแผนที่และลองวางเป้าหมาย ยังไม่สั่งหุ่น), DIAGNOSTICS, NETWORK, SETTINGS

## ตรวจจับคนบนคอม

ครั้งแรก: `python -m pip install -r station/requirements-yolo.txt` (ดาวน์โหลดหลาย GB)

บน Pi ตัวตรวจจับจะรับคอมเมื่อมีรหัสจับคู่ใน `AMR_TOKEN` (service `amr` อ่านจาก `/etc/amr-agent.env` เอง) ถ้ารันเอง:

    . scripts/amr_env.sh && read -rsp 'Pairing code: ' AMR_TOKEN && export AMR_TOKEN
    ros2 run greenhouse_vision person_detector --ros-args --params-file src/greenhouse_vision/config/person_detector.yaml

ในโปรแกรมกด **เริ่มตรวจจับบนคอม** ถ้าผลจากคอมช้ากว่า 0.25 วินาทีหรือหลุด Pi จะตรวจจับเอง

## ข้อจำกัด

- ส่งข้อมูลเป็น HTTP ไม่เข้ารหัส ใช้กับ Wi-Fi ที่ไว้ใจได้เท่านั้น
- ห้ามเปลี่ยนเครือข่ายตอนหุ่นทำงาน โปรแกรมตรวจได้เฉพาะ service `amr` ไม่เห็นการรัน `ros2 launch` เอง
- ภาพกล้องส่งแบบไม่เข้ารหัสเช่นกัน (พอร์ต 8767)
- ยังไม่ได้ตั้งค่าสาย LAN (`eth0` บน Pi ยังเป็น unmanaged)

## ทดสอบ

    python -m unittest discover station

## เช็คกล้องและ LiDAR จากโปรแกรม

กด **เปิดกล้อง + LiDAR** แล้วรอราว 20 วินาที ปุ่มนี้ไม่เปิดมอเตอร์ และจะไม่ยอมเปิดถ้าโปรแกรมหุ่นรันอยู่แล้ว กด **ปิด** หรือปิดโปรแกรมก็ปิดให้ ถ้าคอมค้างหรือเน็ตหลุด Pi จะปิดเองใน 30 วินาที log บน Pi อยู่ที่ `~/amr_sensors.log`

อัปเดตบริการบน Pi ที่ติดตั้งไว้แล้ว:

    sudo install -m 644 station/pi_agent.py /opt/amr_agent.py && sudo systemctl restart amr-agent

## ล็อกคนตาม

กด **ล็อกคนใหม่** แล้วมีเวลา 5 วินาทีให้เดินไปประจำตำแหน่ง (หุ่นไม่ตามใครระหว่างรอ) ระยะที่ดีคือยืนให้กล้องเห็นตัวส่วนใหญ่ ประมาณ 1.5-2 ม.

## แผนที่ (SLAM)

หน้า **03 MAPPING** กด **เริ่มแผนที่ (ถือเดิน)** ถือ LiDAR เดินช้าๆ หมุนนุ่มๆ ให้ตัวคนอยู่ใกล้ LiDAR ไม่เกิน 0.6 ม. (ระยะใกล้กว่านั้นถูกตัดทิ้ง) ตั้งชื่อแล้วกด **บันทึกแผนที่** ได้ไฟล์ `.pgm` + `.yaml` (รูปแบบ map_server) ใน `station/maps/` เปิดดูย้อนหลังได้จากรายการในหน้าเดียวกัน กด **หยุดทำแผนที่** หลังบันทึก (ปิดกล้องและ LiDAR ด้วย)

โหมดถือเดินไม่มี odometry ใช้ลองระบบเท่านั้น บนหุ่นจริง (มอเตอร์เปิด, ใช้ encoder) รันบน Pi:

    ros2 launch greenhouse_vision greenhouse_amr.launch.py mapping:=true lidar_x:=... lidar_y:=...

## สถานะข้อมูล

LIVE = ปัจจุบัน, STALE = เก่าเกินเกณฑ์ (กล้อง/LiDAR 1.5 วินาที, บริการบนหุ่น 12 วินาที, แผนที่ 6 วินาที), OFFLINE = ขาดหาย, ERROR = ระบบนั้นแจ้งผิดพลาด, UNAVAILABLE = ไม่มีแหล่งข้อมูล ค่าที่เก่าจะถูกลบออกจากจอ ความเร็วที่แสดงคือ**คำสั่ง** ไม่ใช่ค่าที่วัดจาก encoder
