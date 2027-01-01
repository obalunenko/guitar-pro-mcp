from guitarpro import parse, write
from .base_controller import GuitarProMixin
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory

logger = logging.getLogger(__name__)

class FileOperationsController(GuitarProMixin):
    """Controller for Guitar Pro file operations."""
    
    def load_file(self, file_path: str) -> None:
        """Load a Guitar Pro file."""
        try:
            logger.info(f"Loading Guitar Pro file: {file_path}")
            self.current_song = parse(file_path)
            self._version_source = (self.current_song, Path(file_path).resolve())
            
            # Log song details
            logger.info(f"File loaded successfully. Song details:")
            logger.info(f"- Title: {self.current_song.title}")
            logger.info(f"- Artist: {self.current_song.artist}")
            logger.info(f"- Tracks: {len(self.current_song.tracks)}")
            
            # Log track details
            for i, track in enumerate(self.current_song.tracks):
                logger.info(f"Track {i}:")
                logger.info(f"- Name: {track.name}")
                logger.info(f"- Strings: {len(track.strings)}")
                logger.info(f"- Measures: {len(track.measures)}")
                
                # Log measure details
                for j, measure in enumerate(track.measures):
                    logger.info(f"  Measure {j}:")
                    logger.info(f"  - Voices: {len(measure.voices)}")
                    for k, voice in enumerate(measure.voices):
                        logger.info(f"    Voice {k}:")
                        logger.info(f"    - Beats: {len(voice.beats)}")
                        for l, beat in enumerate(voice.beats):
                            logger.info(f"      Beat {l}:")
                            logger.info(f"      - Notes: {len(beat.notes)}")
                            
        except Exception as e:
            logger.error(f"Error loading file: {e}")
            raise
        
    def save_file(self, file_path: str) -> None:
        """Save the current song to a Guitar Pro file."""
        self._ensure_song_loaded()
        target = Path(file_path)
        for ti, track in enumerate(self.current_song.tracks):
            for mi, measure in enumerate(track.measures):
                for voice in measure.voices:
                    for beat in voice.beats:
                        strings = [note.string for note in beat.notes]
                        if len(set(strings)) != len(strings) or any(
                            not 1 <= i <= len(track.strings) for i in strings
                        ):
                            raise ValueError(f"Invalid or duplicate string at track {ti}, measure {mi}")
        with TemporaryDirectory(dir=target.parent) as folder:
            temp = Path(folder) / target.name
            write(self.current_song, str(temp))
            parsed = parse(str(temp))
            if len(parsed.tracks) != len(self.current_song.tracks):
                raise ValueError("Track count changed during serialization")
            os.replace(temp, target)
        previous, source = getattr(self, "_version_source", (None, None))
        if previous is self.current_song and source.suffix == target.suffix:
            from history import remember
            try:
                remember(source, target)
            except OSError:
                logger.warning("Previous score unavailable for undo")
        self._version_source = (self.current_song, target.resolve())
            
    def export_to_midi(self, file_path: str) -> bool:
        """
        Export the current song to MIDI format.
        
        Args:
            file_path (str): Path to save the MIDI file
            
        Returns:
            bool: True if successful, False otherwise
        """
        if self.current_song is None:
            logger.warning("No song loaded")
            return False
        
        try:
            # First try to use our custom MIDI exporter
            try:
                from utils.midi_export import convert_to_midi
                return convert_to_midi(self.current_song, file_path)
            except ImportError:
                # Fall back to using the guitarpro.models module if it provides write_midi
                try:
                    from guitarpro.models import write_midi
                    write_midi(self.current_song, file_path)
                    return True
                except (ImportError, AttributeError):
                    # If neither method works, raise an exception
                    raise ImportError("No MIDI export method available")
        except Exception as e:
            logger.error(f"Error exporting to MIDI: {e}")
            return False
            
    def export_to_json(self, file_path: str) -> bool:
        """
        Export the current song to a JSON file.
        
        Args:
            file_path (str): Path to save the JSON file
            
        Returns:
            bool: True if successful, False otherwise
        """
        if self.current_song is None:
            logger.warning("No song loaded")
            return False
            
        try:
            from utils.json_export import export_to_json
            return export_to_json(self.current_song, file_path)
        except Exception as e:
            logger.error(f"Error exporting to JSON: {e}")
            return False
    
    def import_from_json(self, file_path: str) -> bool:
        """
        Import a song from a JSON file.
        
        Args:
            file_path (str): Path to the JSON file
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            from utils.json_export import import_from_json
            import guitarpro as gp
            
            song = import_from_json(file_path, gp)
            if song:
                self.current_song = song
                return True
            return False
        except Exception as e:
            logger.error(f"Error importing from JSON: {e}")
            return False 