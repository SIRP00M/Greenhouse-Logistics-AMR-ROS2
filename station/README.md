# AMR Station (ขั้นแรก: ตั้งค่าเครือข่ายหุ่น)

## บน Pi (ครั้งเดียว)

คัดลอกโฟลเดอร์ `station` ไปที่ Pi แล้วรัน (รหัสเป็นตัวอักษรหรือตัวเลข 8 ตัวขึ้นไป)

    sudo bash install_agent.sh

## บนคอม

ครั้งแรก: `python -m pip install -r station/requirements.txt`

จากนั้นดับเบิลคลิก `start.bat` แล้วใส่ `poom.local` หรือ IP ของ Pi กับรหัสจับคู่ ในหน้าเชื่อมต่อ (ตั้งค่าเครือข่ายอยู่ใน Dashboard)

## ตรวจจับคนบนคอม

ครั้งแรก: `python -m pip install -r station/requirements-yolo.txt` (ดาวน์โหลดหลาย GB)

บน Pi ตัวตรวจจับจะรับคอมเมื่อมีรหัสจับคู่ใน `AMR_TOKEN` (service `amr` อ่านจาก `/etc/amr-agent.env` เอง) ถ้ารันเอง:

    . scripts/amr_env.sh && read -rsp 'Pairing code: ' AMR_TOKEN && export AMR_TOKEN
    ros2 run greenhouse_vision person_detector --ros-args --params-file src/greenhouse_vision/config/person_detector.yaml

ในโปรแกรมกด **ตรวจจับคนบนคอม** ถ้าผลจากคอมช้ากว่า 0.25 วินาทีหรือหลุด Pi จะตรวจจับเอง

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
