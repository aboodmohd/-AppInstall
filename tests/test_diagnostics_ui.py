import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch,MagicMock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PySide6.QtWidgets import QApplication,QPushButton
    import diagnostics_ui as ui
except ImportError:
    ui=None

@unittest.skipIf(ui is None,'PySide6 is optional')
class DiagnosticsUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'XDG_DATA_HOME':str(self.root/'data'),'XDG_STATE_HOME':str(self.root/'state')});self.env.start()
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def settle(self,window,timeout=5):
        # GUI-F14: diagnostics collection is asynchronous; pump the event loop
        # until the in-flight task has delivered its result.
        deadline=time.monotonic()+timeout
        while window._task is not None and time.monotonic()<deadline:
            self.__class__.app.processEvents()
            time.sleep(0.01)
        self.__class__.app.processEvents()
    def test_error_buttons_and_copy_details(self):
        import launch_monitor as m
        spec=dict(key='test:ui',name='UI Example',format='test',desktop=str(self.root/'app.desktop'),command='true')
        m.update_registry(spec['key'],spec);attempt=m.new_attempt(spec);attempt['error']=m.failure('crash','The application exited unexpectedly.');m.SafeLog(attempt['log']).add('Startup test')
        window=ui.FailureWindow(attempt)
        buttons={b.text():b for b in window.findChildren(QPushButton)}
        self.assertIn('View Logs',buttons);self.assertIn('Copy Error Details',buttons)
        clipboard=MagicMock()
        with patch.object(ui.QApplication,'clipboard',return_value=clipboard):buttons['Copy Error Details'].click()
        self.assertIn('UI Example',clipboard.setText.call_args.args[0]);self.assertIn('crash',clipboard.setText.call_args.args[0])
        with patch.object(ui,'LogWindow') as logs:
            buttons['View Logs'].click();logs.assert_called_once_with(attempt['log'],window)
        window.close()
    def test_diagnostics_inventory_and_safe_buttons(self):
        import launch_monitor as m
        spec=dict(key='test:ui',name='UI Example',format='test',desktop=str(self.root/'app.desktop'),command='true')
        m.update_registry(spec['key'],spec)
        window=ui.Diagnostics();self.settle(window)
        self.assertEqual(window.table.rowCount(),1)
        self.assertFalse(window.buttons['Repair Dependency'].isEnabled());self.assertFalse(window.buttons['Port Owner'].isEnabled());self.assertFalse(window.buttons['Uninstall'].isEnabled())
        window.close()
    def test_latest_attempt_and_historical_error_are_labeled_separately(self):
        old=dict(started='2026-11-05T09:30:00+00:00',status='failed',
                 error=dict(category='executable',detail='The executable does not exist.'),log='/tmp/old.log')
        latest=dict(started='2026-11-05T09:33:40+00:00',status='detached_or_exited_unverified',
                    error=None,log='/tmp/latest.log')
        record=dict(key='test:ui',name='UI Example',format='test',desktop='/tmp/ui.desktop',
                    last=latest,last_error=old,history=[latest,old])
        with patch.object(ui.core,'applications',return_value=[record]), \
             patch.object(ui.core,'library_packages',return_value=[]):
            window=ui.Diagnostics();self.settle(window)
            self.assertEqual(window.table.horizontalHeaderItem(3).text(),'Latest attempt')
            self.assertEqual(window.table.horizontalHeaderItem(4).text(),'Last recorded failure')
            summary=window.text.toPlainText()
            self.assertIn('Latest attempt status: detached_or_exited_unverified',summary)
            self.assertIn('Latest attempt error: No error detected;',summary)
            self.assertIn('Most recent recorded failure: executable — The executable does not exist.',summary)
            window.close()

    # --- GUI-F14 regression: async collection, responsiveness, lifecycle ---

    def test_refresh_does_not_block_the_gui_thread(self):
        # A slow collection must not block refresh(); it returns immediately and
        # the busy gate prevents overlapping refreshes.
        import threading
        import launch_monitor as m
        spec=dict(key='test:slow',name='Slow',format='test',desktop=str(self.root/'a.desktop'),command='true')
        m.update_registry(spec['key'],spec)
        window=ui.Diagnostics()
        self.settle(window)
        release=threading.Event()
        def slow_applications():
            release.wait(2)
            return []
        with patch.object(ui.core,'applications',side_effect=slow_applications):
            start=time.monotonic()
            window.refresh()
            elapsed=time.monotonic()-start
            self.assertLess(elapsed,0.5)
            self.assertTrue(window.busy)
            # Overlapping refresh is suppressed while one is in flight.
            window.refresh()
            release.set()
            self.settle(window)
        self.assertFalse(window.busy)
        window.close()

    def test_close_joins_a_running_collection_thread(self):
        # GUI-F14 lifecycle: closing while a collection is in flight joins the
        # thread instead of destroying a running QThread (which aborts).
        import threading
        import launch_monitor as m
        spec=dict(key='test:life',name='Life',format='test',desktop=str(self.root/'b.desktop'),command='true')
        m.update_registry(spec['key'],spec)
        window=ui.Diagnostics()
        self.settle(window)
        release=threading.Event()
        def slow():
            release.wait(0.3)
            return []
        with patch.object(ui.core,'applications',side_effect=slow):
            window.refresh()  # start a collection that lingers briefly
            task=window._task
            self.assertIsNotNone(task)
            release.set()  # let it complete during the close join
            window.close()
        self.assertIsNotNone(task)
        self.assertFalse(task.isRunning(), 'collection thread must be joined on close')

    def test_close_retries_join_when_it_times_out(self):
        # GUI-F14 (independent-review fix): if the collection join times out, the
        # task reference must be KEPT so a later close retries the join — clearing
        # it would let a subsequent close hide the dialog (and let the process
        # exit) while the collection QThread is still running.
        window=ui.Diagnostics()
        self.settle(window)
        task=MagicMock()
        task.wait.side_effect=[False, True]  # first join times out, second succeeds
        window._task=task
        window.busy=True
        window.close()  # first close: join times out -> refused, reference kept
        self.assertIs(window._task, task,
                      'a timed-out join must keep the task reference for retry')
        task.requestInterruption.assert_called()
        window.close()  # second close: join succeeds -> reference dropped, closes
        self.assertIsNone(window._task,
                          'a successful join clears the task reference')

    def test_selection_survives_an_incremental_refresh(self):
        import launch_monitor as m
        first=dict(key='k1',name='One',format='test',desktop='/tmp/1.desktop',command='true')
        second=dict(key='k2',name='Two',format='test',desktop='/tmp/2.desktop',command='true')
        with patch.object(ui.core,'applications',return_value=[first,second]), \
             patch.object(ui.core,'library_packages',return_value=[]):
            window=ui.Diagnostics();self.settle(window)
            self.assertEqual(window.table.rowCount(),2)
            window.table.selectRow(1)
            self.settle(window)
            window.refresh();self.settle(window)
            selected=window.table.selectionModel().selectedRows()
            self.assertTrue(selected)
            self.assertEqual(window.selected()['key'],'k2')
            window.close()


if __name__ == '__main__':
    unittest.main()
