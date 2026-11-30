import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';

/// Account actions: sign up, sign in, password reset and change, profile
/// update and account deletion. Sign-in is handled by Firebase
/// Authentication; the profile (name, date of birth, email) is stored in
/// Firestore at users/{uid}.
class AuthService {
  final FirebaseAuth _auth = FirebaseAuth.instance;
  final FirebaseFirestore _firestore = FirebaseFirestore.instance;

  /// Creates the sign-in account and the profile document. If saving the
  /// profile fails, the new sign-in account is deleted again, so no
  /// half-created account is left behind.
  Future<void> signUp({
    required String name,
    required DateTime dateOfBirth,
    required String email,
    required String password,
  }) async {
    User? createdUser;

    try {
      final credential = await _auth.createUserWithEmailAndPassword(
        email: email.trim(),
        password: password,
      );

      createdUser = credential.user;

      if (createdUser == null) {
        throw FirebaseAuthException(
          code: 'account-creation-failed',
          message: 'The account could not be created.',
        );
      }

      await _firestore.collection('users').doc(createdUser.uid).set({
        'name': name.trim(),
        'dateOfBirth': Timestamp.fromDate(dateOfBirth),
        'email': createdUser.email,
        'defaultEmergencyContactId': null,
      });
    } catch (error) {
      if (createdUser != null) {
        try {
          await createdUser.delete();
        } catch (_) {}
      }

      rethrow;
    }
  }

  Future<void> signIn({required String email, required String password}) async {
    await _auth.signInWithEmailAndPassword(
      email: email.trim(),
      password: password,
    );
  }

  Future<void> sendPasswordResetEmail({required String email}) async {
    await _auth.sendPasswordResetEmail(email: email.trim());
  }

  Future<void> updatePersonalInformation({
    required String name,
    required DateTime dateOfBirth,
  }) async {
    final user = _auth.currentUser;

    if (user == null) {
      throw FirebaseAuthException(
        code: 'user-not-signed-in',
        message: 'No signed-in user was found.',
      );
    }

    await _firestore.collection('users').doc(user.uid).update({
      'name': name.trim(),
      'dateOfBirth': Timestamp.fromDate(dateOfBirth),
    });
  }

  /// Asks for the current password again (Firebase requires a recent
  /// sign-in), then sets the new one.
  Future<void> changePassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    final user = _auth.currentUser;
    final email = user?.email;

    if (user == null || email == null) {
      throw FirebaseAuthException(
        code: 'user-not-signed-in',
        message: 'No signed-in user was found.',
      );
    }

    final credential = EmailAuthProvider.credential(
      email: email,
      password: currentPassword,
    );

    await user.reauthenticateWithCredential(credential);
    await user.updatePassword(newPassword);
  }

  /// Deletes the user's assessments, contacts, profile and sign-in account.
  Future<void> deleteAccount({required String password}) async {
    final user = _auth.currentUser;
    final email = user?.email;

    if (user == null || email == null) {
      throw FirebaseAuthException(
        code: 'user-not-signed-in',
        message: 'No signed-in user was found.',
      );
    }

    final credential = EmailAuthProvider.credential(
      email: email,
      password: password,
    );

    await user.reauthenticateWithCredential(credential);

    final userDocument = _firestore.collection('users').doc(user.uid);

    final userSnapshot = await userDocument.get();
    final savedData = userSnapshot.data();

    // Copies are kept so that, if deleting the sign-in account fails, the
    // user is not left with an account whose saved data has gone.
    final savedSubmissions =
        await _readAll(userDocument.collection('symptomSubmissions'));
    final savedContacts =
        await _readAll(userDocument.collection('emergencyContacts'));

    await _deleteAll(savedSubmissions);
    await _deleteAll(savedContacts);
    await userDocument.delete();

    try {
      await user.delete();
      await _auth.signOut();
    } catch (error) {
      if (savedData != null) {
        await userDocument.set(savedData);
      }
      await _restoreAll(savedSubmissions);
      await _restoreAll(savedContacts);

      rethrow;
    }
  }

  Future<List<QueryDocumentSnapshot<Map<String, dynamic>>>> _readAll(
    CollectionReference<Map<String, dynamic>> collection,
  ) async {
    final snapshot = await collection.get();
    return snapshot.docs;
  }

  // Firestore allows at most 500 writes in one batch.
  static const int _batchSize = 400;

  Future<void> _deleteAll(
    List<QueryDocumentSnapshot<Map<String, dynamic>>> documents,
  ) async {
    for (var start = 0; start < documents.length; start += _batchSize) {
      final batch = _firestore.batch();
      for (final document in documents.skip(start).take(_batchSize)) {
        batch.delete(document.reference);
      }
      await batch.commit();
    }
  }

  Future<void> _restoreAll(
    List<QueryDocumentSnapshot<Map<String, dynamic>>> documents,
  ) async {
    for (var start = 0; start < documents.length; start += _batchSize) {
      final batch = _firestore.batch();
      for (final document in documents.skip(start).take(_batchSize)) {
        batch.set(document.reference, document.data());
      }
      await batch.commit();
    }
  }
}
