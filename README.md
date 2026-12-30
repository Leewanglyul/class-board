# 모둠 프로젝트 보드

교사 PC에서 켜 두면 학생이 같은 네트워크에서 **주소와 수업 코드만으로** 들어와 함께 쓰는 모둠 과제 보드입니다. 학생 계정, 앱 설치, 클라우드가 필요 없습니다.

- **학생:** 자기 모둠의 과제 카드를 옮기고, 결과물 링크와 막힌 점을 남깁니다.
- **교사:** 모둠별 진행률을 보고, 피드백을 보내고, 결과물을 확인해 완료 처리합니다.
- **자료:** 교사 PC의 `data` 폴더에만 저장됩니다.

## 쓰기

Releases에서 최신 `ClassBoard-windows-x64.zip`을 받아 압축을 풀고 `ClassBoard.exe`를 실행합니다. 자세한 방법은 [사용안내.md](사용안내.md)에 있습니다.

접속이 암호화되지 않는 http이므로 **교실 네트워크에서만** 쓰고 인터넷에 공개하지 마세요. 실명 대신 별명을 쓰게 합니다.

## 개발

Python 3.10 이상이면 추가 설치 없이 실행됩니다. Windows에서는 `start.bat`을 눌러도 됩니다.

```
python server.py --open
python test_server.py
```

| 파일 | 내용 |
| --- | --- |
| `server.py` | 서버, 권한 규칙, 저장(SQLite) |
| `web/` | 학생과 교사 화면 |
| `test_server.py` | 임시 자료로 하는 서버 시험 |
| `.github/workflows/build.yml` | 시험, exe 제작, 배포 |

## 새 버전 배포

버전 태그를 올리면 GitHub Actions가 시험하고 exe를 만들어 Releases에 올립니다.

```
git tag v0.1.1
git push origin v0.1.1
```

## 라이선스

[MIT](LICENSE). 저작권 표시와 라이선스 문구를 남기면 자유롭게 쓰고 고치고 나눌 수 있습니다.
