"""Small helper for running slow work off the wx main thread."""

import threading
from concurrent.futures import ThreadPoolExecutor

import wx
from wx.lib.newevent import NewEvent


ProgressEvent, EVT_PROGRESS = NewEvent()
ResultEvent, EVT_RESULT = NewEvent()


class BackgroundRunner:
    """Run one task at a time and deliver results as wx events.

    Worker functions receive a ``threading.Event`` as their first argument and
    must not touch any wx object. Results are posted back with ``wx.PostEvent``
    and handled on the GUI thread.
    """

    def __init__(self, handler):
        self.handler = handler
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.cancel_event = threading.Event()

    def submit(self, function, *args, **kwargs):
        self.cancel()
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.cancel_event = threading.Event()
        cancel = self.cancel_event

        def worker():
            try:
                result = function(cancel, *args, **kwargs)
            except Exception as exc:  # report everything to the UI thread
                self._post(ResultEvent(data={
                    'ok': False,
                    'error': '{}: {}'.format(type(exc).__name__, exc),
                }))
            else:
                self._post(ResultEvent(data={
                    'ok': True,
                    'result': result,
                }))

        return self.executor.submit(worker)

    def cancel(self):
        self.cancel_event.set()

    def report(self, current, total, message=''):
        self._post(ProgressEvent(data={
            'current': current,
            'total': total,
            'message': message,
        }))

    def _post(self, event):
        # wx.CallAfter is the portable way to hand work from a worker thread
        # to the GUI thread; PostEvent itself is not thread-safe on every
        # platform.
        wx.CallAfter(wx.PostEvent, self.handler, event)
