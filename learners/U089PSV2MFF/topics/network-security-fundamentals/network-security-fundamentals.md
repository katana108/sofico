---
topic: "network-security-fundamentals"
source: "Network Security Course Material (image/diagram-based content)"
created: 2026-04-03
tags: ["concept", "principle", "definition", "relationship"]
---

# Network Security Fundamentals

Network security is the practice of protecting computer networks and their data from unauthorized access, misuse, malfunction, modification, destruction, or improper disclosure. It encompasses both hardware and software technologies and targets a variety of threats, working to stop them from entering or spreading within a network.

## Key Concepts

- **Authentication**: The process of verifying the identity of a user, device, or system before granting access. Common methods include passwords, certificates, and multi-factor authentication (MFA).
- **Authorization**: Determines what an authenticated user is permitted to do — distinct from authentication, which only confirms identity.
- **Encryption**: The transformation of readable data (plaintext) into an unreadable format (ciphertext) using an algorithm and a key, ensuring data confidentiality during transmission or storage.
- **Firewall**: A network security device (hardware or software) that monitors and controls incoming and outgoing network traffic based on predetermined security rules, forming a barrier between trusted and untrusted networks.
- **Intrusion Detection System (IDS)**: A system that monitors network traffic for suspicious activity and known threats, generating alerts when such activity is detected.
- **Intrusion Prevention System (IPS)**: Similar to an IDS but also takes action to block or prevent detected threats, not merely alert administrators.
- **VPN (Virtual Private Network)**: A technology that creates an encrypted, secure tunnel over a public network, allowing remote users to connect to a private network as if they were physically present.
- **CIA Triad**: The foundational model of information security consisting of Confidentiality (preventing unauthorized access), Integrity (ensuring data is not altered), and Availability (ensuring systems and data are accessible when needed).
- **Vulnerability**: A weakness in a system, software, or process that can be exploited by a threat actor to gain unauthorized access or cause harm.
- **Threat**: Any potential danger to information assets, including malware, phishing, denial-of-service attacks, and insider threats.
- **Attack Surface**: The total set of entry points through which an unauthorized user could attempt to enter or extract data from a system.
- **Defense in Depth**: A layered security strategy that uses multiple controls at different levels (physical, technical, administrative) so that if one layer fails, others still provide protection.
- **Network Segmentation**: Dividing a network into smaller sub-networks (segments) to limit the spread of attacks and control access between zones.
- **Public Key Infrastructure (PKI)**: A framework for managing digital certificates and public-key encryption, enabling secure communications and identity verification at scale.
- **Zero Trust Model**: A security framework that assumes no user or device — inside or outside the network — should be trusted by default; every access request must be verified.

---

## Anki Questions

### Recall

**Q1:** What are the three components of the CIA Triad?
**A1:** The CIA Triad consists of Confidentiality (preventing unauthorized access to data), Integrity (ensuring data is accurate and unaltered), and Availability (ensuring data and systems are accessible when needed).

**Q2:** What is the difference between an IDS and an IPS?
**A2:** An IDS (Intrusion Detection System) monitors traffic and generates alerts for suspicious activity but does not block threats. An IPS (Intrusion Prevention System) does both — it detects and actively blocks or prevents those threats.

**Q3:** What does a VPN provide, and how does it achieve this?
**A3:** A VPN provides a secure, private connection over a public network by creating an encrypted tunnel, allowing users to transmit data as if they were on a private, local network.

**Q4:** What is the Zero Trust security model?
**A4:** Zero Trust is a security framework that operates on the principle of "never trust, always verify" — no user, device, or network segment is trusted by default, and every access request must be authenticated and authorized regardless of location.

---

### Explain

**Q5:** Why is the distinction between authentication and authorization important in network security?
**A5:** Authentication confirms *who* a user is, while authorization determines *what* they are allowed to do. A system could correctly identify a user (authentication) but still allow too much or too little access without proper authorization controls, leading to security breaches or operational failures.

**Q6:** How does Defense in Depth improve security compared to relying on a single control?
**A6:** Defense in Depth uses multiple overlapping layers of security controls, so if one layer is bypassed or fails, others still protect the system. This significantly reduces the likelihood that a single point of failure will lead to a full compromise.

**Q7:** Why does network segmentation reduce the impact of a successful attack?
**A7:** By dividing the network into isolated segments, an attacker who gains access to one segment cannot freely move to others. This containment limits lateral movement and reduces the overall damage from a breach.

**Q8:** What role does encryption play in maintaining the Confidentiality component of the CIA Triad?
**A8:** Encryption converts readable data into ciphertext that is unreadable without the correct key, ensuring that even if data is intercepted during transmission or stolen from storage, unauthorized parties cannot access its content.

---

### Apply

**Q9:** A company wants to allow remote employees to securely access internal resources over the internet. Which technology would you recommend, and what security benefit does it provide?
**A9:** A VPN is the appropriate solution. It creates an encrypted tunnel between the remote user and the corporate network, protecting data in transit from interception and allowing employees to access internal resources as securely as if they were on-site.

**Q10:** A web application stores user passwords in plaintext. How does this violate security principles, and what should be done instead?
**A10:** Storing passwords in plaintext violates Confidentiality — if the database is breached, all passwords are immediately exposed. Instead, passwords should be hashed using a strong, one-way hashing algorithm (such as bcrypt), ideally combined with salting to prevent rainbow table attacks.

**Q11:** An organization notices unusual outbound traffic spikes late at night when no staff are working. Which security tool would help detect and respond to this, and why?
**A11:** An IPS (or IDS as a first step) should be deployed to monitor for anomalous traffic patterns. The IPS can generate alerts and automatically block suspicious outbound connections, helping to identify potential data exfiltration or malware activity.

**Q12:** How would you apply the principle of network segmentation to protect a hospital's patient records from a ransomware attack originating in the administrative network?
**A12:** By placing patient records on a separate, isolated network segment with strict access controls and firewall rules between segments, a ransomware infection in the administrative network would be prevented from spreading directly to the records segment, limiting the damage.

---

### Connect

**Q13:** How do the concepts of vulnerability and attack surface relate to each other in threat modeling?
**A13:** Vulnerabilities are specific weaknesses within a system, while the attack surface is the total collection of all possible entry points an attacker could use. Every vulnerability contributes to the attack surface — reducing vulnerabilities (through patching, disabling unused services) directly reduces the attack surface and lowers overall risk.

**Q14:** How does the Zero Trust model connect to and reinforce the principles of both authentication/authorization and network segmentation?
**A14:** Zero Trust requires rigorous authentication and authorization for every access request regardless of network location, and it pairs naturally with network segmentation by ensuring that even users already inside a segment must prove they are permitted to access specific resources, preventing unchecked lateral movement.

**Q15:** How does PKI support the CIA Triad, and which components does it most directly address?
**A15:** PKI supports Confidentiality by enabling encrypted communications (via public/private key pairs), Integrity by using digital signatures to verify that data has not been altered, and Authentication (which underpins the Triad) by issuing certificates that verify identities. It most directly addresses Confidentiality and Integrity through its cryptographic mechanisms.