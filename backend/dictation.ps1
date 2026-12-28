# Windows offline dictation. Read 16 kHz mono PCM from stdin, return one line per utterance.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$recognizers = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
$language = $env:OPENCHAT_DICTATION_LOCALE
if (!$language) { $language = (Get-Culture).Name }
$engine = $recognizers | Where-Object { $_.Culture.Name -eq $language } | Select-Object -First 1
if (!$engine) { $engine = $recognizers | Where-Object { $_.Culture.Name -like 'en-*' } | Select-Object -First 1 }
if (!$engine) { $engine = $recognizers[0] }
$listener = [System.Speech.Recognition.SpeechRecognitionEngine]::new($engine)
$inputStream = [System.IO.BinaryReader]::new([Console]::OpenStandardInput())
try {
    $listener.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
        16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
    [Console]::WriteLine('ready')
    while ($true) {
        try { $size = $inputStream.ReadInt32() } catch [System.IO.EndOfStreamException] { break }
        if ($size -lt 2 -or $size -gt 600000) { break }
        $bytes = $inputStream.ReadBytes($size)
        if ($bytes.Length -ne $size) { break }
        $clip = [System.IO.MemoryStream]::new($bytes)
        try {
            $listener.SetInputToAudioStream($clip, $format)
            $lines = while ($result = $listener.Recognize()) {
                if ($result.Text) { $result.Text }
            }
            [Console]::WriteLine(($lines -join ' '))
        } finally {
            $listener.SetInputToNull()
            $clip.Dispose()
        }
    }
} finally {
    $listener.Dispose()
    $inputStream.Dispose()
}
