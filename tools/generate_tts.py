import re
import os
import json
import hashlib
import asyncio
import argparse
import edge_tts
import subprocess

parser = argparse.ArgumentParser(description='Generate bilingual TTS audio for posts.')
parser.add_argument(
    '--force',
    action='store_true',
    help='regenerate every audio file, even when the content hash is unchanged',
)
parser.add_argument(
    '--rebuild-missing',
    action='store_true',
    help='regenerate files that are missing locally even when the hash matches '
         '(useful for restoring a local preview cache)',
)
args = parser.parse_args()

posts_dir = '_posts'
audio_dir = 'assets/audio/posts'
os.makedirs(audio_dir, exist_ok=True)
hashes_file = 'tools/.tts_hashes.json'

if os.path.exists(hashes_file):
    with open(hashes_file, 'r', encoding='utf-8') as f:
        try:
            hashes = json.load(f)
        except json.JSONDecodeError:
            hashes = {}
else:
    hashes = {}

def clean_markdown(text):
    # Ensure line endings are consistent (remove \r) and normalize to \n
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    # Remove YAML Frontmatter
    if text.startswith('---'):
        text = re.sub(r'^---.*?---\n', '', text, flags=re.DOTALL)
    # Remove markdown titles, bold, italics, quotes
    text = re.sub(r'#+\s+', '', text)
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'\*(.*?)\*', r'\1', text)
    text = re.sub(r'>\s+', '', text)
    # Remove code blocks
    text = re.sub(r'```[a-zA-Z]*\n(.*?)\n```', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'`(.*?)`', r'\1', text)
    # Remove HTML tags (e.g. <audio>, <div>)
    text = re.sub(r'<[^>]+>', '', text)
    # Remove Greek and Hebrew characters that TTS engines struggle with
    text = re.sub(r'[\u0370-\u03FF\u1F00-\u1FFF\u0590-\u05FF\uFB1D-\uFB4F]+', '', text)
    return text.strip()

def chunk_text(text, max_chars=1500):
    chunks = []
    current_chunk = []
    current_length = 0
    # Split by newlines first (paragraphs)
    paragraphs = text.split('\n')
    for p in paragraphs:
        p = p.strip()
        if not p:
            continue
        # If a single paragraph is larger than max_chars, split by sentences
        if len(p) > max_chars:
            # Simple sentence splitter: . ? ! for English, 。 ？ ！ for Chinese
            sentences = re.split(r'([.?!。？！])', p)
            # Reconstruct sentences with their punctuation
            reconstructed = []
            for i in range(0, len(sentences) - 1, 2):
                reconstructed.append(sentences[i] + sentences[i+1])
            if len(sentences) % 2 != 0:
                reconstructed.append(sentences[-1])
            
            for s in reconstructed:
                s = s.strip()
                if not s:
                    continue
                if current_length + len(s) > max_chars:
                    if current_chunk:
                        chunks.append(" ".join(current_chunk))
                    current_chunk = [s]
                    current_length = len(s)
                else:
                    current_chunk.append(s)
                    current_length += len(s)
        else:
            if current_length + len(p) > max_chars:
                if current_chunk:
                    chunks.append("\n\n".join(current_chunk))
                current_chunk = [p]
                current_length = len(p)
            else:
                current_chunk.append(p)
                current_length += len(p)
                
    if current_chunk:
        chunks.append("\n\n".join(current_chunk))
    return chunks

def concatenate_audios(input_files, output_file):
    if not input_files:
        return
    if len(input_files) == 1:
        if os.path.exists(output_file):
            os.remove(output_file)
        os.rename(input_files[0], output_file)
        return
        
    list_file_path = output_file + ".txt"
    with open(list_file_path, 'w', encoding='utf-8') as f:
        for file in input_files:
            basename = os.path.basename(file)
            escaped_file = basename.replace("'", "'\\''")
            f.write(f"file '{escaped_file}'\n")
            
    try:
        cmd = [
            'ffmpeg',
            '-f', 'concat',
            '-safe', '0',
            '-i', list_file_path,
            '-c', 'copy',
            '-y',
            output_file
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    except subprocess.CalledProcessError as e:
        print(f"Error concatenating files: {e.stderr.decode('utf-8')}")
        raise e
    finally:
        if os.path.exists(list_file_path):
            os.remove(list_file_path)
        for file in input_files:
            if os.path.exists(file):
                os.remove(file)

async def generate_speech_chunk(text, voice, outfile, retries=4, delay=5):
    for attempt in range(retries):
        try:
            communicate = edge_tts.Communicate(text, voice)
            await communicate.save(outfile)
            return
        except Exception as e:
            print(f"Error on attempt {attempt + 1}/{retries} for {outfile}: {e}")
            if attempt < retries - 1:
                print(f"Retrying in {delay} seconds...")
                await asyncio.sleep(delay)
            else:
                print(f"Failed to generate {outfile} after {retries} attempts.")
                raise e

async def generate_speech(text, voice, outfile, retries=4, delay=5):
    chunks = chunk_text(text, max_chars=1500)
    if len(chunks) == 1:
        await generate_speech_chunk(chunks[0], voice, outfile, retries, delay)
        return
        
    temp_files = []
    for idx, chunk in enumerate(chunks):
        temp_outfile = f"{outfile}.chunk{idx}.mp3"
        print(f"  Generating chunk {idx + 1}/{len(chunks)} ({len(chunk)} chars)...")
        await generate_speech_chunk(chunk, voice, temp_outfile, retries, delay)
        temp_files.append(temp_outfile)
        await asyncio.sleep(0.5)
        
    print(f"  Concatenating {len(chunks)} chunks into {outfile}...")
    concatenate_audios(temp_files, outfile)

async def main():
    has_changes = False
    # Sorting filenames for deterministic iteration
    for filename in sorted(os.listdir(posts_dir)):
        if not filename.endswith('.md'):
            continue
            
        filepath = os.path.join(posts_dir, filename)
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()

        slug = filename.replace('.md', '')
        # Normalize the whole content's line endings before regex
        content = content.replace('\r\n', '\n').replace('\r', '\n')
        content_no_frontmatter = re.sub(r'^---.*?---\n', '', content, flags=re.DOTALL)
        
        en_lines = []
        zh_lines = []
        current_block = []
        
        for line in content_no_frontmatter.split('\n'):
            # Stop parsing if we reach the Bibliography section
            if re.search(r'##\s*(Bibliography|参考文献)', line):
                break
                
            if re.search(r'\{:\s*\.lang-en', line):
                en_lines.append("\n".join(current_block).strip())
                current_block = []
            elif re.search(r'\{:\s*\.lang-zh', line):
                zh_lines.append("\n".join(current_block).strip())
                current_block = []
            else:
                current_block.append(line)
                
        en_text = "\n".join(filter(None, en_lines))
        zh_text = "\n".join(filter(None, zh_lines))
        
        en_text_clean = clean_markdown(en_text)
        zh_text_clean = clean_markdown(zh_text)
        
        en_hash = hashlib.md5(en_text_clean.encode('utf-8')).hexdigest()
        zh_hash = hashlib.md5(zh_text_clean.encode('utf-8')).hexdigest()
        
        en_audio_path = os.path.join(audio_dir, f"{slug}_en.mp3")
        zh_audio_path = os.path.join(audio_dir, f"{slug}_zh.mp3")

        def needs_generation(key, new_hash, audio_path):
            if args.force:
                return True, "forced"
            recorded = hashes.get(key)
            if recorded != new_hash:
                return True, "content change" if recorded is not None else "new audio"
            # Audio may live only on archive.org (CI checkouts have no MP3s),
            # so a missing local file is not a reason to regenerate by default.
            if args.rebuild_missing and not os.path.exists(audio_path):
                return True, "missing file"
            return False, ""

        # Generate EN
        en_needed, reason = needs_generation(f"{slug}_en", en_hash, en_audio_path)
        if en_text_clean and en_needed:
            print(f"Generating EN audio for {slug} ({reason})...")
            await generate_speech(en_text_clean, "en-GB-RyanNeural", en_audio_path)
            hashes[f"{slug}_en"] = en_hash
            has_changes = True
            await asyncio.sleep(1)

        # Generate ZH
        zh_needed, reason = needs_generation(f"{slug}_zh", zh_hash, zh_audio_path)
        if zh_text_clean and zh_needed:
            print(f"Generating ZH audio for {slug} ({reason})...")
            await generate_speech(zh_text_clean, "zh-CN-YunjianNeural", zh_audio_path)
            hashes[f"{slug}_zh"] = zh_hash
            has_changes = True
            await asyncio.sleep(1)

    if has_changes:
        with open(hashes_file, 'w', encoding='utf-8') as f:
            json.dump(hashes, f, indent=2, sort_keys=True)
        print("Audio generation completed and hashes updated.")
    else:
        print("All audio files are up to date.")

if __name__ == '__main__':
    asyncio.run(main())
