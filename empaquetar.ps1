# Crea la aplicación de escritorio para Windows en dist\Invernaderos (con Invernaderos.exe).
# Solo lo necesita quien genera el ejecutable: JDK 17+ (trae jpackage) y Maven 3.9+.
# Quien solo usa la aplicación no necesita Java: el paquete trae su propio Java.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Ejecutar([string]$programa, [string[]]$argumentos) {
    & $programa @argumentos
    if ($LASTEXITCODE -ne 0) { throw "Falló: $programa $($argumentos -join ' ')" }
}

Ejecutar 'mvn' @('-B', '-f', 'java/pom.xml', '-DskipTests', 'package')
Copy-Item 'java/target/invernaderos-1.0.0.jar' 'java/target/libs/' -Force

if (Test-Path 'dist') { Remove-Item 'dist' -Recurse -Force }
Ejecutar 'jpackage' @(
    '--type', 'app-image',
    '--name', 'Invernaderos',
    '--app-version', '1.0.0',
    '--vendor', 'EPN',
    '--input', 'java/target/libs',
    '--main-jar', 'invernaderos-1.0.0.jar',
    '--main-class', 'ec.edu.epn.invernaderos.Lanzador',
    '--dest', 'dist'
)
Compress-Archive -Path 'dist/Invernaderos' -DestinationPath 'dist/Invernaderos-windows.zip' -Force
Write-Host 'Listo: dist\Invernaderos\Invernaderos.exe (y dist\Invernaderos-windows.zip para compartirlo).'
