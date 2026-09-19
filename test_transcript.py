import os
import http.cookiejar
import requests
from youtube_transcript_api import YouTubeTranscriptApi, YouTubeTranscriptApiException

video_id = "hemdcWNBs-k"

def main():
    print(f"Testing video ID: {video_id}")
    
    cookie_jar = http.cookiejar.MozillaCookieJar('cookies.txt')
    if os.path.exists('cookies.txt'):
        print("cookies.txt found. Loading...")
        try:
            cookie_jar.load(ignore_discard=True, ignore_expires=True)
            print("cookies.txt loaded successfully.")
        except Exception as e:
            print(f"Failed to load cookies.txt: {e}")
    else:
        print("cookies.txt not found. Proceeding without cookies.")
        
    session = requests.Session()
    session.cookies = cookie_jar
    
    ytt_api = YouTubeTranscriptApi(http_client=session)
    
    try:
        print("Calling ytt_api.list(video_id)...")
        transcript_list = ytt_api.list(video_id)
        
        # We need to get an actual Transcript object from the TranscriptList
        # Let's see what methods it has by just iterating
        for t in transcript_list:
            print(f"Found transcript track: {t}")
            # Fetch it
            try:
                snippets = t.fetch()
                # snippet could be dict or FetchedTranscriptSnippet depending on version
                # In 1.2.4 it's FetchedTranscriptSnippet object, and .text returns the string
                # Wait, no. In youtube-transcript-api 0.1.x it returned a list of dicts.
                # Let's inspect the first snippet
                if len(snippets) > 0:
                    first_snippet = snippets[0]
                    if isinstance(first_snippet, dict):
                        full_text = " ".join([snippet['text'] for snippet in snippets])
                    else:
                        # Assuming it's an object with .text
                        full_text = " ".join([snippet.text for snippet in snippets])
                    print(f"Transcript length: {len(full_text)}")
                    print("First 500 characters:")
                    print(full_text[:500])
                    return
            except Exception as e:
                print(f"Failed to fetch track {t}: {type(e).__name__} - {e}")
                
        print("No successful tracks fetched.")
        
    except YouTubeTranscriptApiException as e:
        print(f"YouTubeTranscriptApiException occurred: {type(e).__name__}")
        print(e)
    except Exception as e:
        print(f"An unexpected exception occurred: {type(e).__name__}")
        print(e)

if __name__ == "__main__":
    main()
