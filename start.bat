@echo off
setlocal
cd /d "%~dp0"
where docker >nul 2>&1 || goto :missing
docker info >nul 2>&1
if errorlevel 1 docker desktop start
if errorlevel 1 goto :failed

docker compose up -d --build --wait --wait-timeout 180
if errorlevel 1 goto :failed
for /f "tokens=2 delims=:" %%P in ('docker compose port web 8000') do (
    echo Ready at http://localhost:%%P/
    start "" "http://localhost:%%P/"
)
docker compose exec -T web python manage.py shell -c "from accounts.models import User; import sys; sys.exit(0 if User.objects.filter(is_superuser=True).exists() else 1)" >nul
if not errorlevel 1 exit /b 0
choice /m "Create a website administrator now"
if errorlevel 2 exit /b 0
docker compose exec web python manage.py createsuperuser
if errorlevel 1 goto :failed
exit /b 0

:missing
echo Install Docker Desktop with Linux containers first.
goto :end
:failed
echo Please check the error above. For service logs, run docker compose logs --tail 40.
:end
pause
exit /b 1
