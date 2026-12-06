import type { Dictionaries } from '../core';
import en from './en';
import es from './es';
import fr from './fr';
import de from './de';
import pt from './pt';
import it from './it';
import nl from './nl';
import pl from './pl';
import hi from './hi';

/** All interface dictionaries. Add a language: create messages/<code>.ts and list it here and in core.INTERFACE_LOCALES. */
export const DICTIONARIES: Dictionaries = { en, es, fr, de, pt, it, nl, pl, hi };
