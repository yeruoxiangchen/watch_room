package lab.watch;

import java.net.*;

/** A separate test JVM maps Bilibili HTTPS requests to the loopback fixture.
 * The production jar contains neither this hook nor configurable login endpoints. */
public final class BiliAccountFixture {
    public static void main(String[] args) throws Exception {
        int port=Integer.parseInt(System.getenv("TEST_BILI_PORT"));
        org.apache.catalina.webresources.TomcatURLStreamHandlerFactory.disable();
        URL.setURLStreamHandlerFactory(protocol->{
            if (!protocol.equals("https")) return null;
            return new URLStreamHandler() {
                @Override protected URLConnection openConnection(URL url) throws java.io.IOException {
                    try {return new URI("http://127.0.0.1:"+port+url.getFile()).toURL().openConnection();}
                    catch(URISyntaxException e){throw new java.io.IOException(e);}
                }
            };
        });
        App.main(args);
    }
}
