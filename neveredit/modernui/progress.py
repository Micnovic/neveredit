"""Small helper for running slow work off the wx main thread."""

import threading
from concurrent.futures import ThreadPoolExecutor, wait

import wx
from wx.lib.newevent import NewEvent


ProgressEvent, EVT_PROGRESS = NewEvent()
ResultEvent, EVT_RESULT = NewEvent()


class BackgroundRunner:
    """Run one task at a time and deliver results as wx events.

    Worker functions receive a ``threading.Event`` as their first argument and
    must not touch any wx object. Results are handed back with ``wx.CallAfter``
    and handled on the GUI thread. Events carry a generation number so a stale
    result cannot replace the outcome of a newer task.
    """

    def __init__(self, handler, name='main'):
        self.handler = handler
        # The name travels with events so one handler can serve several
        # independent runners (e.g. module work and resource-list filtering).
        self.name = name
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.cancel_event = threading.Event()
        self.generation = 0
        self._local = threading.local()
        self._future = None
        self._shutdown = False

    def submit(self, function, *args, **kwargs):
        if self._shutdown:
            return None

        self.cancel()
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.executor = ThreadPoolExecutor(max_workers=1)

        self.generation += 1
        generation = self.generation
        self.cancel_event = threading.Event()
        cancel = self.cancel_event

        def worker():
            self._local.generation = generation
            try:
                result = function(cancel, *args, **kwargs)
            except Exception as exc:
                # A cancelled task is expected to raise; it must not produce a
                # visible error, especially after a newer task has started.
                if not cancel.is_set():
                    self._post(ResultEvent(data={
                        'ok': False,
                        'error': '{}: {}'.format(type(exc).__name__, exc),
                        'generation': generation,
                        'runner': self.name,
                    }))
            else:
                self._post(ResultEvent(data={
                    'ok': True,
                    'result': result,
                    'generation': generation,
                    'runner': self.name,
                }))

        self._future = self.executor.submit(worker)
        return self._future

    def cancel(self):
        self.cancel_event.set()

    def report(self, current, total, message=''):
        generation = getattr(self._local, 'generation', self.generation)
        self._post(ProgressEvent(data={
            'current': current,
            'total': total,
            'message': message,
            'generation': generation,
            'runner': self.name,
        }))

    def shutdown(self, timeout=2.0):
        """Cancel outstanding work and wait briefly for the worker to stop."""
        self._shutdown = True
        self.cancel()
        self.executor.shutdown(wait=False, cancel_futures=True)
        if self._future is not None:
            wait([self._future], timeout=timeout)
        self._future = None

    def _post(self, event):
        # wx.CallAfter is the portable way to hand work from a worker thread
        # to the GUI thread; PostEvent itself is not thread-safe on every
        # platform.
        wx.CallAfter(wx.PostEvent, self.handler, event)
