# Runs the reader over real in-game screenshots. Put them in a folder and set SAMPLES=that folder.
# Needs the file names used below; skip this if you don't have them.
import os,sys,time;sys.path.insert(0,'/home/claude/bot')
from msabot import verify as V
U=os.environ.get('SAMPLES','/mnt/user-data/uploads')+'/'
cases=[
('hud','58db8392-image.png',4824,'Baked','Mr_Nimrod','ta',True),
('hud session (wrong)','58db8392-image.png',4907,'Baked','Mr_Nimrod','ta',False),
('hud overall (wrong)','58db8392-image.png',4695,'Baked','Mr_Nimrod','ta',False),
('list baked','2f13e2ed-image.png',4824,'Baked','Mr_Nimrod','ta',True),
('list baked 47.80','2f13e2ed-image.png',4780,'Baked','Mr_Nimrod','ta',True),
('list wrong name','2f13e2ed-image.png',4824,'Baked','Someone','ta',False),
('list wrong track','2f13e2ed-image.png',4824,'Maul Rats','Mr_Nimrod','ta',False),
('list maul rats','cfef0904-image.png',3188,'Maul Rats','Mr_Nimrod','ta',True),
('list maul rats Nimrod 36.48','cfef0904-image.png',3648,'Maul Rats','Nimrod','ta',True),
('list maul rats wrong time','cfef0904-image.png',3149,'Maul Rats','Mr_Nimrod','ta',False),
('race photo1','da097cf7-image.png',17169,'Up in Smoke','NPCtopic','r',True),
('race photo1 wrong','da097cf7-image.png',17170,'Up in Smoke','NPCtopic','r',False),
('race photo2 row1','0bbee6ef-image.png',21869,'Up in Smoke','NPCtopic','r',True),
('race photo2 row2','0bbee6ef-image.png',21953,'Up in Smoke','OP_hotlapper','r',True),
('race photo2 swapped','0bbee6ef-image.png',21953,'Up in Smoke','NPCtopic','r',False),
('race photo2 swapped2','0bbee6ef-image.png',21869,'Up in Smoke','OP_hotlapper','r',False),
('race clean','282cbbae-image.png',12496,'Mainlining','BelkaBerserk','r',True),
('race clean wrong time','282cbbae-image.png',12497,'Mainlining','BelkaBerserk','r',False),
]
MODE=os.environ.get('MODE','any_name')
bad=0
for lab,f,cs,tr,nm,kind,exp in cases:
    t=time.time();r=V.verify(open(U+f,'rb').read(),cs,tr,nm,kind,MODE)
    if MODE=='any_name' and ('wrong name' in lab or 'swapped' in lab): exp=True  # the typed name does not have to match
    ok=r.ok==exp;bad+=not ok
    print('PASS' if ok else 'FAIL',lab,'ok=',r.ok,'| time',r.time_found,'ctx',r.context_found,'how',r.how,round(time.time()-t,1),'s')
print('failures',bad)
