import datetime as dt
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from backend.core.errors import ConflictError, SecurityError, ValidationError
from backend.core.files import atomic_write_json, read_json
from backend.system import power as p
from tests.helpers import FakeCommandRunner


class PowerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        env = patch.dict(os.environ, SERVER_MANAGER_STATE_DIR=str(root / 'state'),
                         SERVER_MANAGER_CONFIG_DIR=str(root / 'config'))
        env.start()
        self.addCleanup(env.stop)
        files = patch.multiple(p, RTC=root, NET=root/'net', UPTIME=root/'uptime', ADJTIME=root/'adjtime')
        files.start()
        self.addCleanup(files.stop)
        self.alarm = root/'wakealarm'
        self.alarm.write_text('')
        p.UPTIME.write_text('2000 0')
        self.r = FakeCommandRunner()
        self.plan = p.defaults()
        self.now = dt.datetime(2027, 1, 4, 23, 0, 1, tzinfo=ZoneInfo('Europe/Warsaw'))
        self.cfg, self.stat = p.paths()

    def schedule(self):
        self.plan['off']['enabled'] = True
        atomic_write_json(self.cfg, {'plan':self.plan, 'saved':int(self.now.timestamp())-600})

    def count(self):
        return sum('poweroff' in c for c,_ in self.r.calls)

    def test_confirm(self):
        with self.assertRaises(SecurityError):
            p.save(self.r,'schedule',{'plan':self.plan})
        self.assertFalse(self.r.calls)

    def test_bad_plan(self):
        for key, value in [('time','24:01'),('days',[True]),('days',[]),('enabled',1),('time','00:01\n')]:
            plan = p.defaults()
            plan['off'][key] = value
            with self.assertRaises(ValidationError):
                p.validate(plan)

    def test_cross_midnight_delay(self):
        self.plan['off'].update(enabled=True,time='23:59',days=[6])
        self.plan['wake'].update(enabled=True,time='00:02',days=[0])
        with self.assertRaises(ValidationError):
            p.validate(self.plan)

    def test_skip_missing_hour_and_repeated_hour(self):
        tz = self.now.tzinfo
        row = dict(enabled=True, time='02:15',days=[6])
        for now, day in [(dt.datetime(2026,3,29,1,tzinfo=tz),5),
                         (dt.datetime(2026,10,25,2,20,tzinfo=tz),1)]:
            nxt = dt.datetime.fromtimestamp(p.upcoming(row,now),tz)
            self.assertEqual((nxt.day,nxt.hour,nxt.minute),(day,2,15))

    def test_foreign_alarm_untouched(self):
        self.alarm.write_text('500')
        with self.assertRaises(ConflictError):
            p.program(600,400)
        p.program(None,400)
        self.assertEqual(p.alarm(),500)

    def test_enable_and_cancel_alarm(self):
        self.plan['wake']['enabled'] = True
        p.save(self.r,'schedule',dict(confirmed=True,plan=self.plan))
        self.assertEqual(p.alarm(),read_json(self.stat)['alarm'])
        self.assertTrue(p.alarm())
        p.save(self.r,'schedule',dict(confirmed=True,plan=p.defaults()))
        self.assertIsNone(p.alarm())
        self.assertEqual(self.count(),0)

    def test_plan_rearm_after_boot(self):
        self.plan['wake']['enabled'] = True
        self.schedule()
        p.tick(self.r,self.now)
        initial = p.alarm()
        self.assertEqual(initial,p.upcoming(self.plan['wake'],self.now))
        self.assertEqual(self.count(),1)
        self.alarm.write_text('')
        p.tick(self.r,self.now+dt.timedelta(hours=9))
        self.assertEqual(p.alarm(),initial+86400)
        self.assertEqual(self.count(),1)

    def test_no_rtc_blocks_poweroff(self):
        self.plan['wake']['enabled'] = True
        self.schedule()
        self.alarm.unlink()
        p.tick(self.r,self.now)
        self.assertEqual(self.count(),0)
        self.assertIn('RTC',read_json(self.stat)['issue'])

    def test_no_catchup_or_duplicate(self):
        self.schedule()
        p.tick(self.r,self.now+dt.timedelta(minutes=1))
        self.assertEqual(self.count(),0)
        p.tick(self.r,self.now)
        p.tick(self.r,self.now)
        self.assertEqual(self.count(),1)

    def test_boot_guard(self):
        self.schedule()
        p.UPTIME.write_text('30 0')
        p.tick(self.r,self.now)
        self.assertEqual(self.count(),0)

    def test_job_guard(self):
        self.schedule()
        with patch.object(p,'list_jobs',return_value=[{'state':'running'}]):
            p.tick(self.r,self.now)
        p.tick(self.r,self.now)
        self.assertEqual(self.count(),0)

    def test_wol_validate_and_verify(self):
        nic = p.NET/'eth0'
        (nic/'device').mkdir(parents=True)
        mac = '02:00:00:00:00:11'
        (nic/'address').write_text(mac)
        (nic/'type').write_text('1')
        mode = ['d']
        def handle(c,_):
            if '-s' in c:
                mode[0] = c[-1]
            return 0,'Supports Wake-on: pumbg\nWake-on: '+mode[0]+'\n',''
        self.r = FakeCommandRunner(binaries={'ethtool'}, handler=handle)
        payload = dict(name='eth0',mac=mac,enabled=True,confirmed=True)
        with self.assertRaises(ValidationError):
            p.save(self.r,'wol',dict(payload,name='eth0;bad'))
        p.save(self.r,'wol',payload)
        self.assertEqual(mode[0],'g')
        mode[0]='d'
        p.tick(self.r,self.now)
        self.assertEqual(mode[0],'g')
        p.save(self.r,'wol',dict(payload,enabled=False))
        self.assertEqual(mode[0],'d')
        self.assertIsNone(p.alarm())

    def test_spring_gap_blocks_overnight_shutdown(self):
        self.plan['wake'].update(enabled=True,time='02:15',days=[6])
        self.schedule()
        now = dt.datetime(2027,3,27,23,0,1,tzinfo=self.now.tzinfo)
        p.tick(self.r,now)
        self.assertEqual(self.count(),0)

    def test_uninstall_cancels_only_own_schedule(self):
        self.plan['wake']['enabled'] = True
        self.schedule()
        p.tick(self.r,self.now+dt.timedelta(minutes=1))
        self.assertTrue(p.alarm())
        p.uninstall()
        self.assertFalse(p.alarm())
        self.assertFalse(read_json(self.cfg)['plan']['off']['enabled'])
        self.assertFalse(read_json(self.cfg)['plan']['wake']['enabled'])
