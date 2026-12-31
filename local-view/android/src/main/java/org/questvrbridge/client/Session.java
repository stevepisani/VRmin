// SPDX-License-Identifier: GPL-3.0-only
package org.questvrbridge.client;

import java.io.*;
import java.net.Socket;
import java.security.*;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import javax.net.ssl.*;

/** Verify the USB-provisioned certificate before disclosing any application bytes. */
final class Session {
    private Session() {}
    static SSLSocket open(Socket raw, byte[] der, byte[] token) throws IOException, GeneralSecurityException {
        if (token.length != 32) throw new IOException("Missing pairing token");
        X509Certificate cert = (X509Certificate)CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(der));
        cert.checkValidity();
        KeyStore pins = KeyStore.getInstance(KeyStore.getDefaultType());
        pins.load(null, null);
        pins.setCertificateEntry("desk", cert);
        TrustManagerFactory tm = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        tm.init(pins);
        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(null, tm.getTrustManagers(), null);
        SSLSocket tls = (SSLSocket)ctx.getSocketFactory()
            .createSocket(raw, raw.getInetAddress().getHostAddress(), raw.getPort(), true);
        try {
            tls.setEnabledProtocols(new String[]{"TLSv1.3"});
            tls.setSoTimeout(6000);
            tls.startHandshake();
            if (!MessageDigest.isEqual(der, tls.getSession().getPeerCertificates()[0].getEncoded()))
                throw new SSLPeerUnverifiedException("Unexpected Mac certificate");
            // The only application bytes this client ever sends.
            tls.getOutputStream().write(token);
            tls.getOutputStream().flush();
            return tls;
        } catch (IOException | GeneralSecurityException | RuntimeException e) {
            try { tls.close(); } catch (IOException ignored) {}
            throw e;
        }
    }
}
