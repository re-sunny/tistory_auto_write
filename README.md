# Tistory Auto Login

Automatically logs in to Tistory (Kakao account) and opens your target blog URL.

## 1) Install

```powershell
python -m venv .venv
. .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
```

## 2) Configure `.env`

Create `.env` in this folder:

```env
TISTORY_ID=your_kakao_id
TISTORY_PW=your_password
```

You can also copy from `.env.example`.

## 3) Run

```powershell
python .\login_tistory.py --target-url "https://<your-blog>.tistory.com/manage"
```
`<your-blog>`를 실제 티스토리 서브도메인으로 바꿔서 실행하세요.
예: `python .\login_tistory.py --target-url "https://learning-sunny.tistory.com/manage"`

After first successful login, `tistory_state.json` is saved and reused on next runs.

## Options

- `--headless`: run without browser UI
- `--keep-open`: keep browser open after completion
- `--state-file <path>`: custom storage state path

## Notes

- If Kakao asks for MFA/captcha, automation may pause/fail.
- Complete verification once manually, then rerun the script.
