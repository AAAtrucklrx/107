package cn.xiaowo.app;

import java.util.UUID;

/** Per-window, per-document consent and replay boundary. Contains no durable storage. */
final class SchoolAutofillState {
    static final class Candidate {
        final String username, password;
        Candidate(String username, String password) { this.username=username; this.password=password; }
    }
    private boolean active=true, remember, automatic, offered;
    private final String expectedStudentId;
    private String nonce="", documentUrl="";
    private Candidate candidate;
    SchoolAutofillState(boolean automatic, boolean remember, String expectedStudentId) {
        this.automatic=automatic;this.remember=remember;
        this.expectedStudentId=expectedStudentId==null?"":expectedStudentId.trim();
    }
    String navigate(String url) { documentUrl=url==null?"":url;nonce=UUID.randomUUID().toString();return nonce; }
    String syncDocument(String url) { return documentUrl.equals(url) ? nonce : navigate(url); }
    String nonce() { return nonce; }
    boolean accepts(String origin, boolean mainFrame, String currentUrl, String suppliedNonce) {
        return active && mainFrame && nonce.equals(suppliedNonce) && !nonce.isEmpty()
            && SchoolPolicy.allowedAutofillOrigin(origin) && SchoolPolicy.allowedAutofillPage(currentUrl)
            && documentUrl.equals(currentUrl);
    }
    boolean offer(String savedStudentId) {
        if(!canRecover(savedStudentId) || offered) return false;
        offered=true;return true;
    }
    boolean canRecover(String savedStudentId) {
        return active && remember && sameOwner(savedStudentId);
    }
    boolean automatic() { return active && automatic; }
    void stopAutomatic() { automatic=false; }
    void remember(boolean enabled) { remember=enabled;if(!enabled){candidate=null;automatic=false;offered=true;} }
    boolean remembering() { return active && remember; }
    void rejectSubmission() { candidate=null;automatic=false; }
    void capture(String username, String password) {
        if(!active || !remember) return;
        String normalized=username==null?"":username.trim();
        if(!normalized.matches("[A-Za-z0-9]{1,128}") || password==null || password.isEmpty()
            || password.length()>4096 || password.indexOf('\0')>=0 || !sameOwner(normalized)) {candidate=null;return;}
        candidate=new Candidate(normalized,password);
    }
    Candidate verified(String studentId) {
        Candidate result=candidate;candidate=null;
        return active && remember && result!=null && studentId!=null && sameOwner(studentId)
            && result.username.equalsIgnoreCase(studentId.trim()) ? result : null;
    }
    private boolean sameOwner(String id) {
        return id!=null && (expectedStudentId.isEmpty() || expectedStudentId.equalsIgnoreCase(id.trim()));
    }
    void close() { active=false;automatic=false;remember=false;candidate=null;nonce="";documentUrl=""; }
}
