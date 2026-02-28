Traceback (most recent call last):
  File "C:\Users\sunny\Desktop\study\tistory_auto_login\login_tistory.py", line 593, in <module>
    raise SystemExit(run())
                     ^^^^^
  File "C:\Users\sunny\Desktop\study\tistory_auto_login\login_tistory.py", line 531, in run
    page.goto(args.target_url, wait_until="domcontentloaded")
  File "C:\Users\sunny\Desktop\study\tistory_auto_login\venv\Lib\site-packages\playwright\sync_api\_generated.py", line 9024, in goto
    self._sync(
  File "C:\Users\sunny\Desktop\study\tistory_auto_login\venv\Lib\site-packages\playwright\_impl\_sync_base.py", line 115, in _sync
    return task.result()
           ^^^^^^^^^^^^^
  File "C:\Users\sunny\Desktop\study\tistory_auto_login\venv\Lib\site-packages\playwright\_impl\_page.py", line 552, in goto
    return await self._main_frame.goto(**locals_to_params(locals()))
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sunny\Desktop\study\tistory_auto_login\venv\Lib\site-packages\playwright\_impl\_frame.py", line 145, in goto
    await self._channel.send("goto", locals_to_params(locals()))
  File "C:\Users\sunny\Desktop\study\tistory_auto_login\venv\Lib\site-packages\playwright\_impl\_connection.py", line 61, in send
    return await self._connection.wrap_api_call(
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sunny\Desktop\study\tistory_auto_login\venv\Lib\site-packages\playwright\_impl\_connection.py", line 528, in wrap_api_call
    raise rewrite_error(error, f"{parsed_st['apiName']}: {error}") from None
playwright._impl._errors.Error: Page.goto: Protocol error (Page.navigate): Cannot navigate to invalid URL
Call log:
  - navigating to "https://<your-blog>.tistory.com/manage", waiting until "domcontentloaded"

