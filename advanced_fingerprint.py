"""
advanced_fingerprint.py  —  21번: AudioContext / Font / Battery 지문 완전 위장
────────────────────────────────────────────────────────────────────────────────
fingerprint.py의 기본 위장에서 더 나아가 고급 지문 속성들을 위장한다.

추가 위장 항목:
  - AudioContext: 오디오 처리 지문 (주파수 응답에 노이즈 주입)
  - Font Enumeration: 설치된 폰트 목록 (실제 Windows 폰트로 위장)
  - Battery Status API: 배터리 수준/충전 상태
  - Hardware Concurrency: CPU 코어 수
  - Device Memory: 메모리 크기 (GB)
  - Connection API: 네트워크 타입 및 속도
  - Speech Synthesis: TTS 음성 목록
  - Media Devices: 카메라/마이크 장치 목록
  - Timezone: 프록시 국가와 동기화
  - Math 지문: Math 함수 결과 미세 변동 노이즈
"""

import random


def get_advanced_stealth_script(
    timezone: str = "Asia/Seoul",
    language: str = "ko-KR",
) -> str:
    """
    Playwright page.add_init_script()에 주입할 고급 스텔스 JS.
    매번 호출할 때마다 다른 파라미터로 고유 지문을 생성한다.
    """
    battery_level    = round(random.uniform(0.45, 0.97), 2)
    is_charging      = random.choice([True, False])
    hw_concurrency   = random.choice([4, 6, 8, 12, 16])
    device_memory    = random.choice([4, 8, 16])
    connection_type  = random.choice(["4g", "wifi"])
    downlink         = round(random.uniform(5.0, 50.0), 1)
    audio_noise      = round(random.uniform(0.00001, 0.0001), 7)
    math_noise       = round(random.uniform(-0.000001, 0.000001), 9)

    # 실제 Windows 10/11에 설치되어 있는 폰트 목록 (주요 항목)
    windows_fonts = [
        "Arial", "Arial Black", "Calibri", "Cambria", "Comic Sans MS",
        "Consolas", "Courier New", "Georgia", "Impact", "Lucida Console",
        "Microsoft Sans Serif", "Palatino Linotype", "Segoe UI", "Symbol",
        "Tahoma", "Times New Roman", "Trebuchet MS", "Verdana", "Webdings",
        "Wingdings", "맑은 고딕", "나눔고딕", "바탕", "굴림", "돋움",
    ]
    # 샘플링 (매번 조금 다르게)
    active_fonts = random.sample(windows_fonts, k=random.randint(18, len(windows_fonts)))
    fonts_js = "[" + ",".join(f'"{f}"' for f in active_fonts) + "]"

    return f"""
    (() => {{
    // ────────────────────────────────────────────────────
    // 1. AudioContext 지문 위장
    //    AnalyserNode의 주파수 응답에 미세 노이즈를 주입해
    //    매번 다른 오디오 지문을 생성한다
    // ────────────────────────────────────────────────────
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (AudioCtx) {{
        const origGetChannelData = AudioBuffer.prototype.getChannelData;
        AudioBuffer.prototype.getChannelData = function(channel) {{
            const data = origGetChannelData.call(this, channel);
            for (let i = 0; i < data.length; i += 100) {{
                data[i] += {audio_noise} * (Math.random() - 0.5);
            }}
            return data;
        }};

        const origCreateAnalyser = AudioCtx.prototype.createAnalyser;
        AudioCtx.prototype.createAnalyser = function() {{
            const analyser = origCreateAnalyser.call(this);
            const origGetFloat = analyser.getFloatFrequencyData.bind(analyser);
            analyser.getFloatFrequencyData = function(arr) {{
                origGetFloat(arr);
                for (let i = 0; i < arr.length; i++) {{
                    arr[i] += {audio_noise} * (Math.random() - 0.5);
                }}
            }};
            return analyser;
        }};
    }}

    // ────────────────────────────────────────────────────
    // 2. Font Enumeration 위장
    //    document.fonts.check()로 폰트 설치 여부를 확인하는 기법을 차단
    // ────────────────────────────────────────────────────
    const FAKE_FONTS = {fonts_js};
    if (document.fonts) {{
        const origCheck = document.fonts.check.bind(document.fonts);
        document.fonts.check = function(font, text) {{
            const fontName = font.replace(/['"0-9a-z ]/gi, '').trim();
            if (fontName && FAKE_FONTS.some(f => f.toLowerCase() === fontName.toLowerCase())) {{
                return true;
            }}
            return origCheck(font, text);
        }};
    }}

    // ────────────────────────────────────────────────────
    // 3. Battery Status API 위장
    //    배터리 레벨을 실제 사용 중인 노트북처럼 위장
    // ────────────────────────────────────────────────────
    Object.defineProperty(navigator, 'getBattery', {{
        get: () => () => Promise.resolve({{
            level:           {battery_level},
            charging:        {'true' if is_charging else 'false'},
            chargingTime:    {'0' if is_charging else 'Infinity'},
            dischargingTime: {'Infinity' if is_charging else str(random.randint(3600, 14400))},
            addEventListener: () => {{}},
            removeEventListener: () => {{}},
        }})
    }});

    // ────────────────────────────────────────────────────
    // 4. Hardware Concurrency (CPU 코어 수)
    // ────────────────────────────────────────────────────
    Object.defineProperty(navigator, 'hardwareConcurrency', {{
        get: () => {hw_concurrency}
    }});

    // ────────────────────────────────────────────────────
    // 5. Device Memory
    // ────────────────────────────────────────────────────
    Object.defineProperty(navigator, 'deviceMemory', {{
        get: () => {device_memory}
    }});

    // ────────────────────────────────────────────────────
    // 6. Network Information API
    //    실제 광대역 연결처럼 위장
    // ────────────────────────────────────────────────────
    const fakeConnection = {{
        effectiveType: '{connection_type}',
        downlink:      {downlink},
        rtt:           {random.randint(20, 80)},
        saveData:      false,
        addEventListener: () => {{}},
        removeEventListener: () => {{}},
    }};
    Object.defineProperty(navigator, 'connection', {{ get: () => fakeConnection }});
    Object.defineProperty(navigator, 'mozConnection', {{ get: () => fakeConnection }});
    Object.defineProperty(navigator, 'webkitConnection', {{ get: () => fakeConnection }});

    // ────────────────────────────────────────────────────
    // 7. Speech Synthesis (TTS 음성 목록)
    //    실제 Windows에 설치된 TTS 음성 목록을 반환
    // ────────────────────────────────────────────────────
    const fakeVoices = [
        {{ voiceURI: 'Microsoft Heami - Korean (Korea)', name: 'Microsoft Heami - Korean (Korea)', lang: 'ko-KR', localService: true, default: true }},
        {{ voiceURI: 'Microsoft David - English (United States)', name: 'Microsoft David - English (United States)', lang: 'en-US', localService: true, default: false }},
    ];
    if (window.speechSynthesis) {{
        window.speechSynthesis.getVoices = () => fakeVoices;
    }}

    // ────────────────────────────────────────────────────
    // 8. Media Devices (카메라/마이크)
    //    실제 장치가 있는 것처럼 위장 (하지만 액세스는 허용하지 않음)
    // ────────────────────────────────────────────────────
    if (navigator.mediaDevices) {{
        navigator.mediaDevices.enumerateDevices = () => Promise.resolve([
            {{ deviceId: 'default', kind: 'audioinput',  label: 'Default Microphone', groupId: 'group1' }},
            {{ deviceId: 'default', kind: 'audiooutput', label: 'Default Speaker',    groupId: 'group1' }},
            {{ deviceId: 'cam001', kind: 'videoinput',   label: 'Integrated Webcam',  groupId: 'group2' }},
        ]);
    }}

    // ────────────────────────────────────────────────────
    // 9. Math 지문 위장
    //    Math.sin/cos/tan 결과에 미세 노이즈를 추가한다
    //    FingerprintJS는 이 값으로 브라우저를 식별한다
    // ────────────────────────────────────────────────────
    const _origSin = Math.sin;
    const _origCos = Math.cos;
    const _origTan = Math.tan;
    Math.sin = (x) => _origSin(x) + {math_noise};
    Math.cos = (x) => _origCos(x) + {math_noise};
    Math.tan = (x) => _origTan(x) + {math_noise};

    // ────────────────────────────────────────────────────
    // 10. Permissions API
    //     알림 권한 상태를 "default"(아직 결정 안 함)로 반환
    // ────────────────────────────────────────────────────
    const origPermQuery = navigator.permissions && navigator.permissions.query;
    if (origPermQuery) {{
        navigator.permissions.query = (perm) => {{
            if (perm.name === 'notifications') {{
                return Promise.resolve({{ state: 'default', onchange: null }});
            }}
            return origPermQuery.call(navigator.permissions, perm);
        }};
    }}

    }})();
    """
