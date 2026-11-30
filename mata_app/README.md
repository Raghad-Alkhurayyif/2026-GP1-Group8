# Ma'ta: Android app

The Flutter app. How to run it, together with the server, is in the
README at the top of the repository.

## Where things are

| path | what it holds |
|---|---|
| `lib/main.dart` | app start: Firebase, the theme, and the first page (welcome or home) |
| `lib/screens/` | one file per page |
| `lib/widgets/` | parts shared by several pages (SOS button, bottom bar, backgrounds, severity scale) |
| `lib/theme/` | colours, type, frosted panels, buttons and page transitions |
| `lib/services/` | accounts, saving assessments, emergency contacts, and calls to the server |
| `lib/sos/` | the SOS flow: location, countdown, emergency number and SMS sending |
| `lib/models/` | the emergency contact record |
| `android/app/src/main/kotlin/` | the Android side of SMS sending and the network country check |
| `firestore.rules` | who may read and write each Firestore collection |

## The assessment, page by page

1. `home_screen.dart`: the user describes their symptoms; the description is saved.
2. `home_screen.dart` (`AnalyzingScreen`): the description goes to the server.
3. `follow_up_questions_screen.dart`: who the assessment is for, and "which kind?" questions.
4. `symptom_review_screen.dart`: the user confirms or removes each symptom found.
5. `symptom_details_screen.dart`: severity and duration of each confirmed symptom.
6. `symptom_completion_screen.dart`: shown once the assessment is saved.

## The SOS flow

`widgets/sos_button.dart` opens `screens/sos_screen.dart`, which shows the
phases run by `sos/sos_controller.dart`. Test runs that send no SMS use
`--dart-define=SOS_TEST_MODE=true`.
